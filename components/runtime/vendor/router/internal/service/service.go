package service

import (
	"codex-persona-router/internal/health"
	"codex-persona-router/internal/mainhistory"
	"codex-persona-router/internal/model"
	"codex-persona-router/internal/router"
	"context"
	"fmt"
	"sync"
	"time"
)

type AcceptFunc func(model.Inbound) (model.Job, error)
type Adapter interface {
	Platform() string
	Run(context.Context, AcceptFunc) error
	Deliver(context.Context, model.Job) error
}
type FunctionalAdapter struct {
	Name        string
	RunFunc     func(context.Context) error
	DeliverFunc func(context.Context, model.Job) error
}

func (f FunctionalAdapter) Platform() string                            { return f.Name }
func (f FunctionalAdapter) Run(ctx context.Context, _ AcceptFunc) error { return f.RunFunc(ctx) }
func (f FunctionalAdapter) Deliver(ctx context.Context, job model.Job) error {
	return f.DeliverFunc(ctx, job)
}

type DeliveryMux struct{ adapters map[string]Adapter }

func NewDeliveryMux(adapters []Adapter) (*DeliveryMux, error) {
	m := &DeliveryMux{adapters: map[string]Adapter{}}
	for _, a := range adapters {
		name := a.Platform()
		if name == "" || m.adapters[name] != nil {
			return nil, fmt.Errorf("invalid adapter set")
		}
		m.adapters[name] = a
	}
	return m, nil
}
func (m *DeliveryMux) Send(ctx context.Context, job model.Job) error {
	adapter := m.adapters[job.Platform]
	if adapter == nil {
		return fmt.Errorf("delivery adapter unavailable")
	}
	return adapter.Deliver(ctx, job)
}

type Service struct {
	Router       *router.Router
	Health       *health.Server
	History      *mainhistory.Server
	Adapters     []Adapter
	Probe        func(context.Context) error
	DrainTimeout time.Duration
	DrainPoll    time.Duration
}

const DefaultDrainTimeout = 120 * time.Second

func (s *Service) Run(parent context.Context) error {
	if s.Router == nil || s.Health == nil {
		return fmt.Errorf("incomplete service")
	}
	if err := s.Health.Start(); err != nil {
		return err
	}
	defer s.Health.Close()
	if s.History != nil {
		if err := s.History.Start(); err != nil {
			return err
		}
		defer s.History.Close()
	}
	if s.Probe != nil {
		backoff := 100 * time.Millisecond
		for {
			if err := s.Probe(parent); err == nil {
				break
			}
			timer := time.NewTimer(backoff)
			select {
			case <-parent.Done():
				timer.Stop()
				return nil
			case <-timer.C:
			}
			if backoff < 5*time.Second {
				backoff *= 2
				if backoff > 5*time.Second {
					backoff = 5 * time.Second
				}
			}
		}
	}
	workCtx, stopWork := context.WithCancel(context.WithoutCancel(parent))
	defer stopWork()
	intakeCtx, stopIntake := context.WithCancel(context.WithoutCancel(parent))
	defer stopIntake()
	errs := make(chan error, len(s.Adapters)+1)
	var wg sync.WaitGroup
	wg.Add(1)
	go func() { defer wg.Done(); errs <- s.Router.Run(workCtx) }()
	for _, adapter := range s.Adapters {
		a := adapter
		wg.Add(1)
		go func() { defer wg.Done(); errs <- a.Run(intakeCtx, s.Router.Accept) }()
	}
	s.Health.SetReady(true)
	if s.History != nil {
		s.History.SetReady(true)
	}
	var result error
	select {
	case <-parent.Done():
	case err := <-errs:
		if err != nil && err != context.Canceled {
			result = err
		}
	}
	s.Health.SetReady(false)
	if s.History != nil {
		s.History.SetReady(false)
	}
	s.Router.Drain()
	stopIntake()

	drainTimeout := s.DrainTimeout
	if drainTimeout <= 0 {
		drainTimeout = DefaultDrainTimeout
	}
	drainPoll := s.DrainPoll
	if drainPoll <= 0 {
		drainPoll = 20 * time.Millisecond
	}
	deadline := time.NewTimer(drainTimeout)
	poll := time.NewTicker(drainPoll)
drain:
	for {
		complete, err := s.Router.DrainComplete()
		if err != nil {
			if result == nil {
				result = err
			}
			break
		}
		if complete {
			break
		}
		select {
		case <-deadline.C:
			break drain
		case <-poll.C:
		}
	}
	if !deadline.Stop() {
		select {
		case <-deadline.C:
		default:
		}
	}
	poll.Stop()
	stopWork()
	wg.Wait()
	return result
}
