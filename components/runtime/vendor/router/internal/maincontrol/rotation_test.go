package maincontrol

import (
	"bytes"
	"context"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"codex-persona-router/internal/codexapp"
	"codex-persona-router/internal/model"
	"codex-persona-router/internal/store"
)

type rotationThreadsFake struct {
	mu              sync.Mutex
	active          map[string]codexapp.ThreadSummary
	archived        map[string]codexapp.ThreadSummary
	next            int
	archiveFail     map[string]bool
	archiveAckLoss  map[string]bool
	deleteFail      map[string]bool
	resumeFail      map[string]bool
	initializeFail  map[string]bool
	nameFail        map[string]bool
	names           map[string]string
	initialization  map[string]codexapp.FreshInitializationState
	initializeCalls int
	nameCalls       int
}

func newRotationThreads(old string) *rotationThreadsFake {
	return &rotationThreadsFake{
		active: map[string]codexapp.ThreadSummary{
			old: {ID: old, SessionID: old, Cwd: "/workspace", Status: "idle"},
		},
		archived: map[string]codexapp.ThreadSummary{}, archiveFail: map[string]bool{}, archiveAckLoss: map[string]bool{},
		deleteFail: map[string]bool{}, resumeFail: map[string]bool{}, initializeFail: map[string]bool{},
		nameFail: map[string]bool{}, names: map[string]string{},
		initialization: map[string]codexapp.FreshInitializationState{},
	}
}
func (f *rotationThreadsFake) StartFreshThread(_ context.Context, projectID string) (codexapp.ThreadSummary, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.next++
	id := "fresh-" + string(rune('a'+f.next))
	s := codexapp.ThreadSummary{ID: id, SessionID: id, Cwd: "/workspace", Status: "idle", ProjectID: projectID}
	f.active[id] = s
	f.initialization[id] = codexapp.FreshInitializationAbsent
	return s, nil
}
func (f *rotationThreadsFake) InitializeFreshThread(_ context.Context, id string) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.initializeCalls++
	if f.initializeFail[id] {
		return errors.New("initialization failed")
	}
	if _, ok := f.active[id]; !ok {
		return errors.New("missing")
	}
	f.initialization[id] = codexapp.FreshInitializationComplete
	return nil
}
func (f *rotationThreadsFake) FreshInitializationState(_ context.Context, id string) (codexapp.FreshInitializationState, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	state, ok := f.initialization[id]
	if !ok {
		return codexapp.FreshInitializationInvalid, errors.New("missing")
	}
	return state, nil
}
func (f *rotationThreadsFake) ReadThread(_ context.Context, id string) (codexapp.ThreadSummary, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	s, ok := f.active[id]
	if !ok {
		return codexapp.ThreadSummary{}, errors.New("missing")
	}
	return s, nil
}
func (f *rotationThreadsFake) SetThreadName(_ context.Context, id, name string) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.nameCalls++
	if f.nameFail[id] {
		return errors.New("naming failed")
	}
	s, ok := f.active[id]
	if !ok || name == "" {
		return errors.New("missing")
	}
	s.Name = name
	f.active[id] = s
	f.names[id] = name
	return nil
}
func (f *rotationThreadsFake) ResumeThreadIdle(_ context.Context, id string) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	if f.resumeFail[id] {
		return errors.New("active")
	}
	if _, ok := f.active[id]; !ok {
		return errors.New("missing")
	}
	return nil
}
func (f *rotationThreadsFake) ArchiveThread(_ context.Context, id string) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	if f.archiveFail[id] {
		return errors.New("archive failed")
	}
	s, ok := f.active[id]
	if !ok {
		if _, archived := f.archived[id]; archived {
			return nil
		}
		return errors.New("missing")
	}
	delete(f.active, id)
	f.archived[id] = s
	if f.archiveAckLoss[id] {
		return errors.New("ack lost")
	}
	return nil
}
func (f *rotationThreadsFake) UnarchiveThread(_ context.Context, id string) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	s, ok := f.archived[id]
	if !ok {
		return errors.New("missing")
	}
	delete(f.archived, id)
	f.active[id] = s
	return nil
}
func (f *rotationThreadsFake) DeleteThread(_ context.Context, id string) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	if f.deleteFail[id] {
		return errors.New("delete failed")
	}
	delete(f.active, id)
	delete(f.archived, id)
	delete(f.initialization, id)
	return nil
}
func (f *rotationThreadsFake) ArchivedContains(_ context.Context, id string) (bool, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	_, ok := f.archived[id]
	return ok, nil
}
func (f *rotationThreadsFake) ActiveContains(_ context.Context, id string) (bool, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	_, ok := f.active[id]
	return ok, nil
}

func TestFreshValidationRetriesTransientReadState(t *testing.T) {
	st := rotationStore(t)
	threads := newRotationThreads("old")
	var reads int
	wrapped := &transientFreshThreads{rotationThreadsFake: threads, reads: &reads}
	op := &Operator{
		Store: st, Threads: wrapped, Workspace: "/workspace", ProtectedMainTitle: testProtectedMainTitle,
		FreshValidationTimeout: time.Second, FreshValidationPoll: time.Millisecond,
	}
	result, err := op.Rotate(context.Background(), "op-transient-fresh")
	if err != nil || !result.Committed || reads < 2 {
		t.Fatalf("transient fresh state was not retried: result=%+v reads=%d err=%v", result, reads, err)
	}
}

func TestFreshRootWithoutRolloutDoesNotRequireResume(t *testing.T) {
	st := rotationStore(t)
	threads := newRotationThreads("old")
	wrapped := &freshResumeUnsupportedThreads{rotationThreadsFake: threads}
	op := &Operator{Store: st, Threads: wrapped, Workspace: "/workspace", ProtectedMainTitle: testProtectedMainTitle}
	result, err := op.Rotate(context.Background(), "op-fresh-no-rollout")
	if err != nil || !result.Committed {
		t.Fatalf("valid empty fresh root was rejected: result=%+v err=%v", result, err)
	}
}

type freshResumeUnsupportedThreads struct {
	*rotationThreadsFake
}

func (f *freshResumeUnsupportedThreads) ResumeThreadIdle(ctx context.Context, id string) error {
	if id != "old" {
		state, err := f.rotationThreadsFake.FreshInitializationState(ctx, id)
		if err != nil || state != codexapp.FreshInitializationComplete {
			return errors.New("fresh root has no resumable rollout")
		}
	}
	return f.rotationThreadsFake.ResumeThreadIdle(ctx, id)
}

type transientFreshThreads struct {
	*rotationThreadsFake
	reads *int
}

func (f *transientFreshThreads) ReadThread(ctx context.Context, id string) (codexapp.ThreadSummary, error) {
	summary, err := f.rotationThreadsFake.ReadThread(ctx, id)
	if id != "old" && err == nil {
		*f.reads++
		if *f.reads == 1 {
			summary.SessionID = ""
		}
	}
	return summary, err
}

func TestPrecommitAbortDeletesOnlyUnadoptedCandidateAndPersistsCleanup(t *testing.T) {
	st := rotationStore(t)
	threads := newRotationThreads("old")
	op := &Operator{
		Store: st, Threads: threads, Workspace: "/wrong-workspace",
		FreshValidationTimeout: time.Millisecond, FreshValidationPoll: time.Millisecond,
	}
	result, err := op.Rotate(context.Background(), "op-abort-cleanup")
	if err == nil || result.Committed || result.RolledBack || result.CleanupIncomplete {
		t.Fatalf("unexpected abort result=%+v err=%v", result, err)
	}
	record, recordErr := st.Rotation("op-abort-cleanup")
	if recordErr != nil || record.Phase != "aborted" {
		t.Fatalf("abort cleanup phase=%q err=%v", record.Phase, recordErr)
	}
	if _, ok := threads.active["old"]; !ok {
		t.Fatal("precommit abort changed the old canonical main")
	}
	if _, ok := threads.active[record.NewThreadID]; ok {
		t.Fatal("unadopted candidate was not deleted")
	}
}

func TestAbortedCleanupRetryDeletesCandidateAndClosesPhase(t *testing.T) {
	st := rotationStore(t)
	threads := newRotationThreads("old")
	op := &Operator{
		Store: st, Threads: threads, Workspace: "/wrong-workspace",
		FreshValidationTimeout: time.Millisecond, FreshValidationPoll: time.Millisecond,
	}
	threads.deleteFail["fresh-b"] = true
	result, err := op.Rotate(context.Background(), "op-abort-retry")
	if err == nil || !result.CleanupIncomplete {
		t.Fatalf("cleanup failure not reported: result=%+v err=%v", result, err)
	}
	record, _ := st.Rotation("op-abort-retry")
	if record.Phase != "aborted_cleanup_incomplete" {
		t.Fatalf("unexpected incomplete phase %q", record.Phase)
	}
	threads.deleteFail[record.NewThreadID] = false
	result, err = op.Rotate(context.Background(), "op-abort-retry")
	if err == nil || result.CleanupIncomplete {
		t.Fatalf("aborted cleanup retry not closed: result=%+v err=%v", result, err)
	}
	record, _ = st.Rotation("op-abort-retry")
	if record.Phase != "aborted" {
		t.Fatalf("cleanup retry did not persist aborted phase: %q", record.Phase)
	}
}

func rotationStore(t *testing.T) *store.Store {
	t.Helper()
	state := filepath.Join(t.TempDir(), "state")
	if err := os.Mkdir(state, 0700); err != nil {
		t.Fatal(err)
	}
	st, err := store.Open(filepath.Join(state, "router.db"), "p", bytes.Repeat([]byte{7}, 32))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { st.Close() })
	if err := st.Bootstrap("old", []store.OwnerBinding{{Platform: "fake", Account: "a", Owner: "o"}},
		[]store.EndpointBinding{{Platform: "fake", Account: "a", Conversation: "c"}}); err != nil {
		t.Fatal(err)
	}
	return st
}

func TestRotationCommitsFreshRootAndArchivesFormerMain(t *testing.T) {
	st := rotationStore(t)
	threads := newRotationThreads("old")
	op := &Operator{Store: st, Threads: threads, Workspace: "/workspace", ProtectedMainTitle: testProtectedMainTitle}
	result, err := op.Rotate(context.Background(), "op-success")
	if err != nil || !result.Committed || result.CleanupIncomplete {
		t.Fatalf("result=%+v err=%v", result, err)
	}
	ref, _ := st.MainRef()
	if ref.ThreadID == "old" || ref.Generation != 2 {
		t.Fatal("protected main did not rotate by CAS")
	}
	if threads.names[ref.ThreadID] != testProtectedMainTitle {
		t.Fatal("rotated protected main was not named")
	}
	if _, ok := threads.archived["old"]; !ok {
		t.Fatal("former main was not archived")
	}
	again, err := op.Rotate(context.Background(), "op-success")
	if err != nil || !again.Committed || threads.next != 1 {
		t.Fatal("idempotent replay created another thread")
	}
	delete(threads.names, ref.ThreadID)
	summary := threads.active[ref.ThreadID]
	summary.Name = ""
	threads.active[ref.ThreadID] = summary
	again, err = op.Rotate(context.Background(), "op-success")
	if err != nil || !again.Committed ||
		threads.names[ref.ThreadID] != testProtectedMainTitle {
		t.Fatal("committed rotation replay did not repair main name")
	}
}

func TestRotationNamingFailureDoesNotCommitAndRetryIsIdempotent(t *testing.T) {
	st := rotationStore(t)
	threads := newRotationThreads("old")
	op := &Operator{
		Store: st, Threads: threads, Workspace: "/workspace", ProtectedMainTitle: testProtectedMainTitle,
		TestHook: func(phase string) error {
			if phase == "initialized" {
				record, err := st.Rotation("op-name-retry")
				if err != nil {
					return err
				}
				threads.nameFail[record.NewThreadID] = true
			}
			return nil
		},
	}
	result, err := op.Rotate(context.Background(), "op-name-retry")
	if err == nil || result.Committed {
		t.Fatalf("naming failure committed rotation: result=%+v err=%v", result, err)
	}
	ref, _ := st.MainRef()
	if ref.ThreadID != "old" || ref.Generation != 1 {
		t.Fatal("naming failure changed protected main")
	}
	record, err := st.Rotation("op-name-retry")
	if err != nil || record.Phase != "initialized" || threads.next != 1 ||
		threads.initializeCalls != 1 {
		t.Fatalf("naming failure recovery boundary drift: record=%+v err=%v", record, err)
	}
	threads.nameFail[record.NewThreadID] = false
	op.TestHook = nil
	result, err = op.Rotate(context.Background(), "op-name-retry")
	if err != nil || !result.Committed || threads.next != 1 ||
		threads.initializeCalls != 1 ||
		threads.names[record.NewThreadID] != testProtectedMainTitle {
		t.Fatalf("naming retry failed: result=%+v err=%v", result, err)
	}
}

func TestRotationRejectsBusyDataPlaneDimensions(t *testing.T) {
	tests := []struct {
		name string
		busy func(*testing.T, *store.Store)
	}{
		{"queued", func(t *testing.T, st *store.Store) {
			if _, err := st.Enqueue("fake", "a", "event", "main", []byte("x"), nil); err != nil {
				t.Fatal(err)
			}
		}},
		{"external", func(t *testing.T, st *store.Store) {
			if err := st.SetExternalLease("main", "gui", time.Minute); err != nil {
				t.Fatal(err)
			}
		}},
		{"activity", func(t *testing.T, st *store.Store) {
			_, err := st.EnqueueInbound(model.Inbound{Platform: "fake", EventKey: "event", Account: "a", Owner: "o", Conversation: "c", Payload: []byte("x")}, "main", true, time.Minute)
			if err != nil {
				t.Fatal(err)
			}
		}},
		{"outbox", func(t *testing.T, st *store.Store) {
			job, err := st.Enqueue("fake", "a", "event", "main", []byte("x"), []byte("target"))
			if err != nil {
				t.Fatal(err)
			}
			acquired, err := st.Acquire("worker", time.Minute)
			if err != nil || acquired.ID != job.ID {
				t.Fatal("outbox fixture acquire failed")
			}
			if err := st.Transition(job.ID, []model.State{model.Leased}, model.Submitted, "", nil); err != nil {
				t.Fatal(err)
			}
			if err := st.Transition(job.ID, []model.State{model.Submitted}, model.Running, "turn", nil); err != nil {
				t.Fatal(err)
			}
			if err := st.CompleteToOutbox(job.ID, "fake", []byte("target"), []byte("result")); err != nil {
				t.Fatal(err)
			}
		}},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			st := rotationStore(t)
			tc.busy(t, st)
			op := &Operator{Store: st, Threads: newRotationThreads("old"), Workspace: "/workspace", ProtectedMainTitle: testProtectedMainTitle}
			if _, err := op.Rotate(context.Background(), "op-busy"); !errors.Is(err, ErrDataPlaneBusy) {
				t.Fatalf("busy state accepted: %v", err)
			}
		})
	}
}

func TestRotationRejectsActiveOldMain(t *testing.T) {
	st := rotationStore(t)
	threads := newRotationThreads("old")
	threads.resumeFail["old"] = true
	op := &Operator{Store: st, Threads: threads, Workspace: "/workspace", ProtectedMainTitle: testProtectedMainTitle}
	if _, err := op.Rotate(context.Background(), "op-active"); !errors.Is(err, ErrDataPlaneBusy) {
		t.Fatalf("active GUI main accepted: %v", err)
	}
}

func TestGUILeaseArrivingDuringFreshValidationBlocksPrecommitCAS(t *testing.T) {
	st := rotationStore(t)
	threads := newRotationThreads("old")
	op := &Operator{Store: st, Threads: threads, Workspace: "/workspace", ProtectedMainTitle: testProtectedMainTitle}
	op.TestHook = func(phase string) error {
		if phase == "precommit" {
			return st.SetExternalLease("main", "gui-race", time.Minute)
		}
		return nil
	}
	if _, err := op.Rotate(context.Background(), "op-gui-race"); !errors.Is(err, ErrDataPlaneBusy) {
		t.Fatalf("late GUI lease did not block commit: %v", err)
	}
	ref, _ := st.MainRef()
	if ref.ThreadID != "old" || ref.Generation != 1 {
		t.Fatal("late GUI lease raced through protected-main CAS")
	}
	if err := st.ClearExternalLease("main", "gui-race"); err != nil {
		t.Fatal(err)
	}
	op.TestHook = nil
	result, err := op.Rotate(context.Background(), "op-gui-race")
	if err != nil || !result.Committed {
		t.Fatalf("idempotent retry after GUI idle failed: %+v %v", result, err)
	}
}

func TestRotationCrashBoundariesAreIdempotent(t *testing.T) {
	for _, phase := range []string{"created", "initializing", "initialized", "committed", "verified"} {
		t.Run(phase, func(t *testing.T) {
			st := rotationStore(t)
			threads := newRotationThreads("old")
			injected := errors.New("simulated stop")
			op := &Operator{Store: st, Threads: threads, Workspace: "/workspace", ProtectedMainTitle: testProtectedMainTitle, TestHook: func(got string) error {
				if got == phase {
					return injected
				}
				return nil
			}}
			if _, err := op.Rotate(context.Background(), "op-crash"); !errors.Is(err, injected) {
				t.Fatalf("phase hook not reached: %v", err)
			}
			op.TestHook = nil
			result, err := op.Rotate(context.Background(), "op-crash")
			if err != nil || !result.Committed || threads.next != 1 || threads.initializeCalls != 1 {
				t.Fatalf("resume failed result=%+v err=%v starts=%d initializations=%d", result, err, threads.next, threads.initializeCalls)
			}
		})
	}
	t.Run("creating-is-uncertain-and-never-duplicates", func(t *testing.T) {
		st := rotationStore(t)
		threads := newRotationThreads("old")
		op := &Operator{Store: st, Threads: threads, Workspace: "/workspace", ProtectedMainTitle: testProtectedMainTitle, TestHook: func(phase string) error {
			if phase == "creating" {
				return errors.New("simulated stop")
			}
			return nil
		}}
		_, _ = op.Rotate(context.Background(), "op-creating")
		op.TestHook = nil
		if _, err := op.Rotate(context.Background(), "op-creating"); !errors.Is(err, ErrCreateUncertain) {
			t.Fatalf("uncertain creation retried: %v", err)
		}
		if threads.next != 0 {
			t.Fatal("uncertain creation duplicated thread/start")
		}
	})
}

func TestInitializationInProgressNeverDuplicatesTurn(t *testing.T) {
	st := rotationStore(t)
	threads := newRotationThreads("old")
	injected := errors.New("simulated stop")
	op := &Operator{Store: st, Threads: threads, Workspace: "/workspace", ProtectedMainTitle: testProtectedMainTitle, TestHook: func(phase string) error {
		if phase == "initialization_starting" {
			record, err := st.Rotation("op-init-in-progress")
			if err != nil {
				return err
			}
			threads.initialization[record.NewThreadID] = codexapp.FreshInitializationInProgress
			return injected
		}
		return nil
	}}
	if _, err := op.Rotate(context.Background(), "op-init-in-progress"); !errors.Is(err, injected) {
		t.Fatalf("initialization start boundary not reached: %v", err)
	}
	op.TestHook = nil
	if _, err := op.Rotate(context.Background(), "op-init-in-progress"); !errors.Is(err, ErrInitializationUncertain) {
		t.Fatalf("in-progress initialization was not held: %v", err)
	}
	if threads.initializeCalls != 0 {
		t.Fatal("in-progress initialization was duplicated")
	}
	record, _ := st.Rotation("op-init-in-progress")
	threads.initialization[record.NewThreadID] = codexapp.FreshInitializationComplete
	result, err := op.Rotate(context.Background(), "op-init-in-progress")
	if err != nil || !result.Committed || threads.initializeCalls != 0 {
		t.Fatalf("completed initialization replay failed: result=%+v err=%v calls=%d", result, err, threads.initializeCalls)
	}
}

func TestCrashBeforeInitializationSendFailsClosedWithoutDuplicate(t *testing.T) {
	st := rotationStore(t)
	threads := newRotationThreads("old")
	injected := errors.New("simulated stop")
	op := &Operator{Store: st, Threads: threads, Workspace: "/workspace", ProtectedMainTitle: testProtectedMainTitle, TestHook: func(phase string) error {
		if phase == "initialization_starting" {
			return injected
		}
		return nil
	}}
	if _, err := op.Rotate(context.Background(), "op-init-start-crash"); !errors.Is(err, injected) {
		t.Fatalf("initialization start boundary not reached: %v", err)
	}
	op.TestHook = nil
	if _, err := op.Rotate(context.Background(), "op-init-start-crash"); !errors.Is(err, ErrInitializationUncertain) {
		t.Fatalf("uncertain initialization was retried: %v", err)
	}
	if threads.initializeCalls != 0 {
		t.Fatal("uncertain initialization duplicated turn/start")
	}
}

func TestMissingUnmaterializedCandidateAbortsCleanlyWithoutDuplicate(t *testing.T) {
	st := rotationStore(t)
	threads := newRotationThreads("old")
	injected := errors.New("simulated app-server restart")
	op := &Operator{Store: st, Threads: threads, Workspace: "/workspace", ProtectedMainTitle: testProtectedMainTitle, TestHook: func(phase string) error {
		if phase == "initialization_starting" {
			record, err := st.Rotation("op-init-missing")
			if err != nil {
				return err
			}
			threads.mu.Lock()
			delete(threads.active, record.NewThreadID)
			delete(threads.initialization, record.NewThreadID)
			threads.deleteFail[record.NewThreadID] = true
			threads.mu.Unlock()
			return injected
		}
		return nil
	}}
	if _, err := op.Rotate(context.Background(), "op-init-missing"); !errors.Is(err, injected) {
		t.Fatalf("initialization start boundary not reached: %v", err)
	}
	op.TestHook = nil
	result, err := op.Rotate(context.Background(), "op-init-missing")
	if err == nil || result.CleanupIncomplete || threads.initializeCalls != 0 {
		t.Fatalf("missing candidate was not cleanly aborted: result=%+v err=%v calls=%d", result, err, threads.initializeCalls)
	}
	record, recordErr := st.Rotation("op-init-missing")
	if recordErr != nil || record.Phase != "aborted" {
		t.Fatalf("missing candidate phase=%q err=%v", record.Phase, recordErr)
	}
	ref, refErr := st.MainRef()
	if refErr != nil || ref.ThreadID != "old" || ref.Generation != 1 {
		t.Fatalf("protected main changed: ref=%+v err=%v", ref, refErr)
	}
}

func TestOldMainArchiveFailureCommitsAndRetriesCleanup(t *testing.T) {
	st := rotationStore(t)
	threads := newRotationThreads("old")
	threads.archiveFail["old"] = true
	op := &Operator{Store: st, Threads: threads, Workspace: "/workspace", ProtectedMainTitle: testProtectedMainTitle}
	result, err := op.Rotate(context.Background(), "op-cleanup")
	if err != nil || !result.Committed || !result.CleanupIncomplete {
		t.Fatalf("result=%+v err=%v", result, err)
	}
	ref, _ := st.MainRef()
	if ref.ThreadID == "old" {
		t.Fatal("cleanup failure rolled back committed main")
	}
	threads.archiveFail["old"] = false
	result, err = op.Rotate(context.Background(), "op-cleanup")
	if err != nil || !result.Committed || result.CleanupIncomplete {
		t.Fatal("idempotent cleanup retry failed")
	}
}

func TestOldMainArchiveAckLossReconcilesAsComplete(t *testing.T) {
	st := rotationStore(t)
	threads := newRotationThreads("old")
	threads.archiveAckLoss["old"] = true
	op := &Operator{Store: st, Threads: threads, Workspace: "/workspace", ProtectedMainTitle: testProtectedMainTitle}
	result, err := op.Rotate(context.Background(), "op-archive-ack-loss")
	if err != nil || !result.Committed || result.CleanupIncomplete {
		t.Fatalf("result=%+v err=%v", result, err)
	}
	record, err := st.Rotation("op-archive-ack-loss")
	if err != nil || record.Phase != "complete" {
		t.Fatal("archive ACK loss was not reconciled")
	}
}

func TestExplicitRollbackRestoresOldMainAndArchivesNew(t *testing.T) {
	st := rotationStore(t)
	threads := newRotationThreads("old")
	op := &Operator{Store: st, Threads: threads, Workspace: "/workspace", ProtectedMainTitle: testProtectedMainTitle}
	if _, err := op.Rotate(context.Background(), "op-rollback"); err != nil {
		t.Fatal(err)
	}
	result, err := op.Rollback(context.Background(), "op-rollback")
	if err != nil || !result.RolledBack {
		t.Fatalf("result=%+v err=%v", result, err)
	}
	ref, _ := st.MainRef()
	if ref.ThreadID != "old" || ref.Generation != 3 {
		t.Fatal("rollback did not use a new generation")
	}
}

func TestControlErrorsDoNotDiscloseOperationOrThreadIdentifiers(t *testing.T) {
	st := rotationStore(t)
	threads := newRotationThreads("old")
	threads.resumeFail["old"] = true
	sentinel := "SENSITIVE_OPERATION_IDENTIFIER"
	_, err := (&Operator{Store: st, Threads: threads, Workspace: "/workspace", ProtectedMainTitle: testProtectedMainTitle}).Rotate(context.Background(), sentinel)
	if err == nil || strings.Contains(err.Error(), sentinel) || strings.Contains(err.Error(), "old") {
		t.Fatal("control error disclosed protected identifier")
	}
}
