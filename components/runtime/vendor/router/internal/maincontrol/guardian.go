package maincontrol

import (
	"context"
	"fmt"
	"sync/atomic"
	"time"

	"codex-persona-router/internal/codexapp"
	"codex-persona-router/internal/model"
)

// guardianAttemptTimeout is deliberately larger than the app-server resume
// ceiling so a valid cold resume and its surrounding verification can finish.
const guardianAttemptTimeout = 300 * time.Second

type AliasReader interface {
	MainRef() (model.MainRef, error)
}

type ThreadLifecycle interface {
	ReadThread(context.Context, string) (codexapp.ThreadSummary, error)
	SetThreadName(context.Context, string, string) error
	ArchivedContains(context.Context, string) (bool, error)
	UnarchiveThread(context.Context, string) error
	ArchiveThread(context.Context, string) error
	ResumeThreadIdle(context.Context, string) error
}

type lifecycleEvent struct {
	kind, threadID, status string
}

// Signals is deliberately bounded and content-free outside process memory.
// Startup and next-turn reconciliation make dropped notifications safe.
type Signals struct {
	events chan lifecycleEvent
}

func NewSignals() *Signals { return &Signals{events: make(chan lifecycleEvent, 64)} }
func (s *Signals) send(event lifecycleEvent) {
	select {
	case s.events <- event:
	default:
	}
}
func (s *Signals) Connected() { s.send(lifecycleEvent{kind: "connected"}) }
func (s *Signals) Archived(threadID string) {
	s.send(lifecycleEvent{kind: "archived", threadID: threadID})
}
func (s *Signals) StatusChanged(threadID, status string) {
	s.send(lifecycleEvent{kind: "status", threadID: threadID, status: status})
}

type Guardian struct {
	Aliases            AliasReader
	Threads            ThreadLifecycle
	Signals            *Signals
	ProtectedMainTitle string
	Ready              func(bool)
	ready              atomic.Bool
}

func sameMain(a, b model.MainRef) bool {
	return a.ThreadID != "" && a.ThreadID == b.ThreadID && a.Generation == b.Generation
}

// Ensure restores an archived current main and then proves that the same
// generation is resumable and idle. It never restores a thread merely because
// that thread was main in the past.
func (g *Guardian) Ensure(ctx context.Context) error {
	if g.Aliases == nil || g.Threads == nil {
		return fmt.Errorf("main guardian unavailable")
	}
	ref, err := g.Aliases.MainRef()
	if err != nil {
		return fmt.Errorf("protected main unavailable")
	}
	summary, readErr := g.Threads.ReadThread(ctx, ref.ThreadID)
	if readErr != nil {
		if err := g.restoreArchivedCurrent(ctx, ref); err != nil {
			return fmt.Errorf("protected main unavailable")
		}
	} else if summary.ID != ref.ThreadID {
		return fmt.Errorf("protected main verification failed")
	}
	current, err := g.Aliases.MainRef()
	if err != nil || !sameMain(ref, current) {
		return fmt.Errorf("protected main changed")
	}
	if err := g.Threads.ResumeThreadIdle(ctx, ref.ThreadID); err != nil {
		// Some app-server versions can read archived metadata even though the
		// thread is not resumable. Detect and restore that shape before
		// classifying the main as merely busy/unavailable.
		if restoreErr := g.restoreArchivedCurrent(ctx, ref); restoreErr != nil ||
			g.Threads.ResumeThreadIdle(ctx, ref.ThreadID) != nil {
			return fmt.Errorf("protected main is not resumable")
		}
	}
	current, err = g.Aliases.MainRef()
	if err != nil || !sameMain(ref, current) {
		// The operator cannot rotate while this Router owns the singleton, but
		// compensate defensively if a test or corrupted deployment violates
		// that serialization.
		_ = g.Threads.ArchiveThread(ctx, ref.ThreadID)
		return fmt.Errorf("protected main changed")
	}
	// Archived metadata can remain readable while naming is rejected. Restore
	// and verify the current main before reasserting its presentation name.
	// Reassert even when readback matches: automatic GUI titles can diverge.
	if !ValidProtectedMainTitle(g.ProtectedMainTitle) ||
		g.Threads.SetThreadName(ctx, ref.ThreadID, g.ProtectedMainTitle) != nil {
		return fmt.Errorf("protected main naming failed")
	}
	return nil
}

func (g *Guardian) restoreArchivedCurrent(ctx context.Context, ref model.MainRef) error {
	archived, err := g.Threads.ArchivedContains(ctx, ref.ThreadID)
	if err != nil || !archived {
		return fmt.Errorf("protected main is not archived")
	}
	current, err := g.Aliases.MainRef()
	if err != nil || !sameMain(ref, current) {
		return fmt.Errorf("protected main changed")
	}
	if err := g.Threads.UnarchiveThread(ctx, ref.ThreadID); err != nil {
		return fmt.Errorf("protected main restore failed")
	}
	current, err = g.Aliases.MainRef()
	if err != nil || !sameMain(ref, current) {
		_ = g.Threads.ArchiveThread(ctx, ref.ThreadID)
		return fmt.Errorf("protected main changed")
	}
	return nil
}

func (g *Guardian) setReady(value bool) {
	g.ready.Store(value)
	if g.Ready != nil {
		g.Ready(value)
	}
}

// Run handles live archive notifications and reconnect/status hints. Failure
// closes readiness and retries; no identifier or content is logged.
func (g *Guardian) Run(ctx context.Context) {
	if g.Signals == nil {
		return
	}
	for {
		select {
		case <-ctx.Done():
			g.setReady(false)
			return
		case event := <-g.Signals.events:
			if event.kind == "status" && event.status != "systemError" &&
				event.status != "notLoaded" && event.status != "idle" {
				continue
			}
			if event.kind == "archived" || event.kind == "status" {
				ref, err := g.Aliases.MainRef()
				if err != nil || ref.ThreadID != event.threadID {
					continue
				}
			}
			// Codex may auto-generate a title after the first real user turn,
			// overwriting the name set before the protected-main CAS. Repair
			// that presentation-only drift on the idle notification without
			// briefly dropping readiness when the repair succeeds.
			if event.kind == "status" && event.status == "idle" {
				attemptCtx, cancel := context.WithTimeout(ctx, guardianAttemptTimeout)
				err := g.Ensure(attemptCtx)
				cancel()
				if err == nil {
					continue
				}
			}
			g.setReady(false)
			backoff := 100 * time.Millisecond
			for {
				attemptCtx, cancel := context.WithTimeout(ctx, guardianAttemptTimeout)
				err := g.Ensure(attemptCtx)
				cancel()
				if err == nil {
					g.setReady(true)
					break
				}
				timer := time.NewTimer(backoff)
				select {
				case <-ctx.Done():
					timer.Stop()
					g.setReady(false)
					return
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
	}
}

type Turner interface {
	Turn(context.Context, string, string, string, []byte, []string, func(string) error) (string, []byte, error)
}

type GuardedTurner struct {
	Guardian *Guardian
	Next     Turner
}

func (g GuardedTurner) Turn(ctx context.Context, threadID, jobID, source string, payload []byte, images []string, started func(string) error) (string, []byte, error) {
	if g.Guardian == nil || g.Next == nil {
		return "", nil, &model.PreSubmitError{Err: fmt.Errorf("protected main unavailable")}
	}
	if err := g.Guardian.Ensure(ctx); err != nil {
		return "", nil, &model.PreSubmitError{Err: err}
	}
	ref, err := g.Guardian.Aliases.MainRef()
	if err != nil || ref.ThreadID != threadID {
		return "", nil, &model.PreSubmitError{Err: fmt.Errorf("protected main changed")}
	}
	return g.Next.Turn(ctx, threadID, jobID, source, payload, images, started)
}
