package maincontrol

import (
	"bytes"
	"context"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"codex-persona-router/internal/codexapp"
	"codex-persona-router/internal/store"
)

func initializationStore(t *testing.T) *store.Store {
	t.Helper()
	state := filepath.Join(t.TempDir(), "state")
	if err := os.Mkdir(state, 0700); err != nil {
		t.Fatal(err)
	}
	st, err := store.Open(
		filepath.Join(state, "router.db"), "fresh",
		bytes.Repeat([]byte{9}, 32))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { st.Close() })
	return st
}

func initializationThreads() *rotationThreadsFake {
	threads := newRotationThreads("unused")
	delete(threads.active, "unused")
	return threads
}

func initialBindings() ([]store.OwnerBinding, []store.EndpointBinding) {
	return []store.OwnerBinding{{
			Platform: "fake", Account: "account", Owner: "owner",
		}}, []store.EndpointBinding{{
			Platform: "fake", Account: "account", Conversation: "conversation",
		}}
}

func TestInitialMainCommitsGenerationOneAndBindingsAtomically(t *testing.T) {
	st := initializationStore(t)
	threads := initializationThreads()
	owners, endpoints := initialBindings()
	op := &Operator{Store: st, Threads: threads, Workspace: "/workspace", ProtectedMainTitle: testProtectedMainTitle}
	result, err := op.Initialize(context.Background(), "init-success", owners, endpoints)
	if err != nil || !result.Committed || result.CleanupIncomplete {
		t.Fatalf("result=%+v err=%v", result, err)
	}
	ref, err := st.MainRef()
	if err != nil || ref.Generation != 1 || ref.ThreadID == "" {
		t.Fatalf("generation 1 missing: ref=%+v err=%v", ref, err)
	}
	if threads.names[ref.ThreadID] != testProtectedMainTitle {
		t.Fatal("initial protected main was not named")
	}
	authorized, err := st.OwnerAuthorized("fake", "account", "owner")
	if err != nil || !authorized {
		t.Fatal("initial owner binding missing")
	}
	alias, err := st.ResolveEndpoint("fake", "account", "conversation", "")
	if err != nil || alias != "main" {
		t.Fatal("initial endpoint binding missing")
	}
	again, err := op.Initialize(context.Background(), "init-success", owners, endpoints)
	if err != nil || !again.Committed || threads.next != 1 ||
		threads.initializeCalls != 1 {
		t.Fatal("idempotent replay created duplicate initialization work")
	}
	delete(threads.names, ref.ThreadID)
	summary := threads.active[ref.ThreadID]
	summary.Name = ""
	threads.active[ref.ThreadID] = summary
	again, err = op.Initialize(context.Background(), "init-success", owners, endpoints)
	if err != nil || !again.Committed ||
		threads.names[ref.ThreadID] != testProtectedMainTitle {
		t.Fatal("committed initialization replay did not repair main name")
	}
}

func TestInitialMainNamingFailureDoesNotCommitAndRetryIsIdempotent(t *testing.T) {
	st := initializationStore(t)
	threads := initializationThreads()
	owners, endpoints := initialBindings()
	op := &Operator{
		Store: st, Threads: threads, Workspace: "/workspace", ProtectedMainTitle: testProtectedMainTitle,
		TestHook: func(phase string) error {
			if phase == "init_initialized" {
				record, err := st.Rotation("init-name-retry")
				if err != nil {
					return err
				}
				threads.nameFail[record.NewThreadID] = true
			}
			return nil
		},
	}
	result, err := op.Initialize(
		context.Background(), "init-name-retry", owners, endpoints)
	if err == nil || result.Committed {
		t.Fatalf("naming failure committed initial main: result=%+v err=%v", result, err)
	}
	if _, err := st.MainRef(); err == nil {
		t.Fatal("naming failure exposed protected main")
	}
	record, err := st.Rotation("init-name-retry")
	if err != nil || record.Phase != "init_initialized" || threads.next != 1 ||
		threads.initializeCalls != 1 {
		t.Fatalf("naming failure recovery boundary drift: record=%+v err=%v", record, err)
	}
	threads.nameFail[record.NewThreadID] = false
	op.TestHook = nil
	result, err = op.Initialize(
		context.Background(), "init-name-retry", owners, endpoints)
	if err != nil || !result.Committed || threads.next != 1 ||
		threads.initializeCalls != 1 ||
		threads.names[record.NewThreadID] != testProtectedMainTitle {
		t.Fatalf("naming retry failed: result=%+v err=%v", result, err)
	}
}

func TestInitialMainRejectsCompetingOperation(t *testing.T) {
	st := initializationStore(t)
	if _, _, err := st.BeginMainInitialization("first"); err != nil {
		t.Fatal(err)
	}
	if _, _, err := st.BeginMainInitialization("second"); err == nil {
		t.Fatal("competing first-main operation accepted")
	}
}

func TestInitialMainCrashBoundariesResumeIdempotently(t *testing.T) {
	for _, phase := range []string{
		"init_created", "init_initializing", "init_initialized",
		"init_committed", "init_complete",
	} {
		t.Run(phase, func(t *testing.T) {
			st := initializationStore(t)
			threads := initializationThreads()
			owners, endpoints := initialBindings()
			injected := errors.New("simulated stop")
			op := &Operator{
				Store: st, Threads: threads, Workspace: "/workspace", ProtectedMainTitle: testProtectedMainTitle,
				TestHook: func(got string) error {
					if got == phase {
						return injected
					}
					return nil
				},
			}
			if _, err := op.Initialize(
				context.Background(), "init-crash", owners, endpoints); !errors.Is(err, injected) {
				t.Fatalf("phase hook not reached: %v", err)
			}
			op.TestHook = nil
			result, err := op.Initialize(
				context.Background(), "init-crash", owners, endpoints)
			if err != nil || !result.Committed || threads.next != 1 ||
				threads.initializeCalls != 1 {
				t.Fatalf("resume failed result=%+v err=%v starts=%d turns=%d",
					result, err, threads.next, threads.initializeCalls)
			}
		})
	}
}

func TestInitialMainCreatingUncertaintyNeverDuplicatesRoot(t *testing.T) {
	st := initializationStore(t)
	threads := initializationThreads()
	owners, endpoints := initialBindings()
	op := &Operator{
		Store: st, Threads: threads, Workspace: "/workspace", ProtectedMainTitle: testProtectedMainTitle,
		TestHook: func(phase string) error {
			if phase == "init_creating" {
				return errors.New("simulated stop")
			}
			return nil
		},
	}
	_, _ = op.Initialize(context.Background(), "init-uncertain", owners, endpoints)
	op.TestHook = nil
	if _, err := op.Initialize(
		context.Background(), "init-uncertain", owners, endpoints); !errors.Is(err, ErrCreateUncertain) {
		t.Fatalf("uncertain root creation retried: %v", err)
	}
	if threads.next != 0 {
		t.Fatal("uncertain initialization duplicated thread/start")
	}
}

func TestInitialMainInProgressNeverDuplicatesGreetingTurn(t *testing.T) {
	st := initializationStore(t)
	threads := initializationThreads()
	owners, endpoints := initialBindings()
	injected := errors.New("simulated stop")
	op := &Operator{
		Store: st, Threads: threads, Workspace: "/workspace", ProtectedMainTitle: testProtectedMainTitle,
		TestHook: func(phase string) error {
			if phase == "init_initialization_starting" {
				record, err := st.Rotation("init-in-progress")
				if err != nil {
					return err
				}
				threads.initialization[record.NewThreadID] =
					codexapp.FreshInitializationInProgress
				return injected
			}
			return nil
		},
	}
	if _, err := op.Initialize(
		context.Background(), "init-in-progress", owners, endpoints); !errors.Is(err, injected) {
		t.Fatal("initialization start boundary not reached")
	}
	op.TestHook = nil
	if _, err := op.Initialize(
		context.Background(), "init-in-progress", owners, endpoints); !errors.Is(err, ErrInitializationUncertain) {
		t.Fatalf("in-progress greeting was not held: %v", err)
	}
	if threads.initializeCalls != 0 {
		t.Fatal("uncertain greeting turn was duplicated")
	}
	record, _ := st.Rotation("init-in-progress")
	threads.initialization[record.NewThreadID] =
		codexapp.FreshInitializationComplete
	result, err := op.Initialize(
		context.Background(), "init-in-progress", owners, endpoints)
	if err != nil || !result.Committed || threads.initializeCalls != 0 {
		t.Fatalf("completed greeting recovery failed: %+v %v", result, err)
	}
}

func TestInitialBindingsFailureDoesNotExposeProtectedMain(t *testing.T) {
	st := initializationStore(t)
	threads := initializationThreads()
	op := &Operator{Store: st, Threads: threads, Workspace: "/workspace", ProtectedMainTitle: testProtectedMainTitle}
	invalidOwners := []store.OwnerBinding{{
		Platform: "fake", Account: "", Owner: "owner",
	}}
	if result, err := op.Initialize(
		context.Background(), "init-bindings", invalidOwners, nil); err == nil || result.Committed {
		t.Fatal("invalid binding committed initial main")
	}
	if _, err := st.MainRef(); err == nil {
		t.Fatal("failed binding transaction exposed protected main")
	}
	owners, endpoints := initialBindings()
	result, err := op.Initialize(
		context.Background(), "init-bindings", owners, endpoints)
	if err != nil || !result.Committed {
		t.Fatalf("same-operation binding repair failed: %+v %v", result, err)
	}
}

func TestInitialControlErrorsDoNotDiscloseOperationIdentifier(t *testing.T) {
	st := initializationStore(t)
	sentinel := "SENSITIVE_INITIALIZATION_IDENTIFIER"
	if _, _, err := st.BeginMainInitialization("other-operation"); err != nil {
		t.Fatal(err)
	}
	_, err := (&Operator{
		Store: st, Threads: initializationThreads(), Workspace: "/workspace", ProtectedMainTitle: testProtectedMainTitle,
	}).Initialize(context.Background(), sentinel, nil, nil)
	if err == nil || strings.Contains(err.Error(), sentinel) {
		t.Fatal("initialization error disclosed protected identifier")
	}
}
