package maincontrol

import (
	"context"
	"errors"
	"sync"
	"testing"
	"time"

	"codex-persona-router/internal/codexapp"
	"codex-persona-router/internal/model"
)

type aliasFake struct {
	mu  sync.Mutex
	ref model.MainRef
}

func (a *aliasFake) MainRef() (model.MainRef, error) {
	a.mu.Lock()
	defer a.mu.Unlock()
	return a.ref, nil
}

type lifecycleFake struct {
	mu                        sync.Mutex
	active, archived, resumed map[string]bool
	names                     map[string]string
	nameCalls                 int
	rejectArchivedNaming      bool
	onUnarchive               func()
}

func newLifecycleFake() *lifecycleFake {
	return &lifecycleFake{
		active: map[string]bool{}, archived: map[string]bool{},
		resumed: map[string]bool{}, names: map[string]string{},
	}
}
func (f *lifecycleFake) ReadThread(_ context.Context, id string) (codexapp.ThreadSummary, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	if !f.active[id] {
		return codexapp.ThreadSummary{}, errors.New("missing")
	}
	return codexapp.ThreadSummary{ID: id, Status: "idle", Name: f.names[id]}, nil
}
func (f *lifecycleFake) SetThreadName(_ context.Context, id, name string) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	if !f.active[id] {
		return errors.New("not active")
	}
	if f.rejectArchivedNaming && f.archived[id] {
		return errors.New("archived thread cannot be renamed")
	}
	f.names[id] = name
	f.nameCalls++
	return nil
}
func (f *lifecycleFake) ArchivedContains(_ context.Context, id string) (bool, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	return f.archived[id], nil
}
func (f *lifecycleFake) UnarchiveThread(_ context.Context, id string) error {
	f.mu.Lock()
	if !f.archived[id] {
		f.mu.Unlock()
		return errors.New("not archived")
	}
	delete(f.archived, id)
	f.active[id] = true
	hook := f.onUnarchive
	f.mu.Unlock()
	if hook != nil {
		hook()
	}
	return nil
}
func (f *lifecycleFake) ArchiveThread(_ context.Context, id string) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	if !f.active[id] {
		return errors.New("not active")
	}
	delete(f.active, id)
	f.archived[id] = true
	return nil
}
func (f *lifecycleFake) ResumeThreadIdle(_ context.Context, id string) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	if !f.active[id] || f.archived[id] {
		return errors.New("not active")
	}
	f.resumed[id] = true
	return nil
}

func TestGuardianRestoresWhenArchivedThreadReadStillSucceeds(t *testing.T) {
	aliases := &aliasFake{ref: model.MainRef{ThreadID: "current", Generation: 8}}
	threads := newLifecycleFake()
	// Model an app-server shape where archived metadata remains readable while
	// resume is rejected until unarchive.
	threads.active["current"] = true
	threads.archived["current"] = true
	g := &Guardian{ProtectedMainTitle: testProtectedMainTitle, Aliases: aliases, Threads: threads}
	if err := g.Ensure(context.Background()); err != nil {
		t.Fatal(err)
	}
	if threads.archived["current"] || !threads.resumed["current"] {
		t.Fatal("readable archived current main was not restored")
	}
}

func TestGuardianRestoresReadableArchiveBeforeNaming(t *testing.T) {
	aliases := &aliasFake{ref: model.MainRef{ThreadID: "current", Generation: 8}}
	threads := newLifecycleFake()
	threads.active["current"] = true // Metadata remains readable after archive.
	threads.archived["current"] = true
	threads.rejectArchivedNaming = true
	g := &Guardian{ProtectedMainTitle: testProtectedMainTitle, Aliases: aliases, Threads: threads}
	if err := g.Ensure(context.Background()); err != nil {
		t.Fatal(err)
	}
	if threads.archived["current"] || !threads.resumed["current"] || threads.names["current"] != testProtectedMainTitle {
		t.Fatal("current main must be restored, resumed and named")
	}
}

func TestGuardianStartupRepairsArchivedCurrentMain(t *testing.T) {
	aliases := &aliasFake{ref: model.MainRef{ThreadID: "current", Generation: 4}}
	threads := newLifecycleFake()
	threads.archived["current"] = true
	g := &Guardian{ProtectedMainTitle: testProtectedMainTitle, Aliases: aliases, Threads: threads}
	if err := g.Ensure(context.Background()); err != nil {
		t.Fatal(err)
	}
	if threads.archived["current"] || !threads.resumed["current"] {
		t.Fatal("archived current main was not restored and verified")
	}
}

func TestGuardianRepairsProtectedMainName(t *testing.T) {
	aliases := &aliasFake{ref: model.MainRef{ThreadID: "current", Generation: 4}}
	threads := newLifecycleFake()
	threads.active["current"] = true
	threads.names["current"] = "auto-generated title"
	g := &Guardian{ProtectedMainTitle: testProtectedMainTitle, Aliases: aliases, Threads: threads}
	if err := g.Ensure(context.Background()); err != nil {
		t.Fatal(err)
	}
	if threads.names["current"] != testProtectedMainTitle || threads.nameCalls != 1 {
		t.Fatal("protected main name drift was not repaired exactly once")
	}
	if err := g.Ensure(context.Background()); err != nil {
		t.Fatal(err)
	}
	if threads.names["current"] != testProtectedMainTitle || threads.nameCalls != 2 {
		t.Fatal("protected main name was not idempotently reasserted")
	}
}

func TestGuardianIdleNotificationRepairsGeneratedTitleWithoutReadinessDrop(t *testing.T) {
	aliases := &aliasFake{ref: model.MainRef{ThreadID: "current", Generation: 2}}
	threads := newLifecycleFake()
	threads.active["current"] = true
	threads.names["current"] = "generated"
	signals := NewSignals()
	ready := make(chan bool, 2)
	g := &Guardian{
		Aliases: aliases, Threads: threads, Signals: signals,
		ProtectedMainTitle: testProtectedMainTitle,
		Ready:              func(v bool) { ready <- v },
	}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	go g.Run(ctx)
	signals.StatusChanged("current", "idle")
	deadline := time.After(time.Second)
	for {
		threads.mu.Lock()
		repaired := threads.names["current"] == testProtectedMainTitle
		threads.mu.Unlock()
		if repaired {
			break
		}
		select {
		case <-deadline:
			t.Fatal("idle notification did not repair generated title")
		case <-time.After(time.Millisecond):
		}
	}
	select {
	case <-ready:
		t.Fatal("successful title repair changed readiness")
	case <-time.After(30 * time.Millisecond):
	}
}

func TestGuardianIgnoresFormerMainArchiveNotification(t *testing.T) {
	aliases := &aliasFake{ref: model.MainRef{ThreadID: "new", Generation: 2}}
	threads := newLifecycleFake()
	threads.active["new"] = true
	threads.archived["old"] = true
	signals := NewSignals()
	g := &Guardian{ProtectedMainTitle: testProtectedMainTitle, Aliases: aliases, Threads: threads, Signals: signals}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	go g.Run(ctx)
	signals.Archived("old")
	time.Sleep(30 * time.Millisecond)
	if !threads.archived["old"] {
		t.Fatal("former main was incorrectly restored")
	}
}

func TestGuardianDoesNotDropReadinessForOrdinaryActiveStatus(t *testing.T) {
	aliases := &aliasFake{ref: model.MainRef{ThreadID: "current", Generation: 2}}
	threads := newLifecycleFake()
	threads.active["current"] = true
	signals := NewSignals()
	ready := make(chan bool, 2)
	g := &Guardian{ProtectedMainTitle: testProtectedMainTitle, Aliases: aliases, Threads: threads, Signals: signals, Ready: func(v bool) { ready <- v }}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	go g.Run(ctx)
	signals.StatusChanged("current", "active")
	select {
	case <-ready:
		t.Fatal("ordinary turn status changed guardian readiness")
	case <-time.After(30 * time.Millisecond):
	}
}

func TestGuardianLiveArchiveAndReconnectRepair(t *testing.T) {
	for _, event := range []string{"archive", "reconnect"} {
		t.Run(event, func(t *testing.T) {
			aliases := &aliasFake{ref: model.MainRef{ThreadID: "current", Generation: 3}}
			threads := newLifecycleFake()
			threads.archived["current"] = true
			signals := NewSignals()
			ready := make(chan bool, 8)
			g := &Guardian{ProtectedMainTitle: testProtectedMainTitle, Aliases: aliases, Threads: threads, Signals: signals, Ready: func(value bool) { ready <- value }}
			ctx, cancel := context.WithCancel(context.Background())
			defer cancel()
			go g.Run(ctx)
			if event == "archive" {
				signals.Archived("current")
			} else {
				signals.Connected()
			}
			deadline := time.After(time.Second)
			for {
				select {
				case value := <-ready:
					if value {
						if threads.archived["current"] || !threads.resumed["current"] {
							t.Fatal("repair reported ready before verification")
						}
						return
					}
				case <-deadline:
					t.Fatal("guardian did not repair")
				}
			}
		})
	}
}

func TestGuardianGenerationRaceFailsClosed(t *testing.T) {
	aliases := &aliasFake{ref: model.MainRef{ThreadID: "old", Generation: 1}}
	threads := newLifecycleFake()
	threads.archived["old"] = true
	threads.onUnarchive = func() {
		aliases.mu.Lock()
		aliases.ref = model.MainRef{ThreadID: "new", Generation: 2}
		aliases.mu.Unlock()
	}
	g := &Guardian{ProtectedMainTitle: testProtectedMainTitle, Aliases: aliases, Threads: threads}
	if err := g.Ensure(context.Background()); err == nil {
		t.Fatal("generation race was accepted")
	}
	if threads.resumed["old"] {
		t.Fatal("former generation was verified after CAS change")
	}
	if !threads.archived["old"] {
		t.Fatal("generation-race compensation did not re-archive former main")
	}
}
