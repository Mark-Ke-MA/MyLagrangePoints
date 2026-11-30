package maincontrol

import (
	"context"
	"errors"
	"testing"

	"codex-persona-router/internal/codexapp"
)

type deferredProjectThreads struct{ *rotationThreadsFake }

type wrongCreationProjectThreads struct{ *rotationThreadsFake }

func (f *wrongCreationProjectThreads) StartFreshThread(ctx context.Context, project string) (codexapp.ThreadSummary, error) {
	s, err := f.rotationThreadsFake.StartFreshThread(ctx, project)
	s.ProjectID = "wrong-project"
	return s, err
}

func TestWrongCreationProjectAbortsBeforeInitialization(t *testing.T) {
	st := rotationStore(t)
	f := newRotationThreads("old")
	op := &Operator{Store: st, Threads: &wrongCreationProjectThreads{f}, Workspace: "/workspace", ProtectedMainTitle: testProtectedMainTitle}
	result, err := op.Rotate(context.Background(), "wrong-create-project")
	ref, _ := st.MainRef()
	r, _ := st.Rotation("wrong-create-project")
	if err == nil || result.Committed || f.initializeCalls != 0 || ref.ThreadID != "old" || r.Phase != "aborted" || len(f.active) != 1 {
		t.Fatalf("wrong creation project not cleaned up: %+v %v ref=%+v record=%+v", result, err, ref, r)
	}
}

func (f *deferredProjectThreads) ReadThread(ctx context.Context, id string) (codexapp.ThreadSummary, error) {
	s, err := f.rotationThreadsFake.ReadThread(ctx, id)
	if id != "old" && f.initialization[id] != codexapp.FreshInitializationComplete {
		s.ProjectID = ""
	}
	return s, err
}

func TestProjectBecomesReadableAfterInitialization(t *testing.T) {
	st := rotationStore(t)
	f := newRotationThreads("old")
	old := f.active["old"]
	old.ProjectID = "cabinet"
	f.active["old"] = old
	op := &Operator{Store: st, Threads: &deferredProjectThreads{f}, Workspace: "/workspace", ProtectedMainTitle: testProtectedMainTitle}
	result, err := op.Rotate(context.Background(), "deferred-project")
	if err != nil || !result.Committed || f.next != 1 || f.initializeCalls != 1 {
		t.Fatalf("deferred project rejected: %+v %v creates=%d initializes=%d", result, err, f.next, f.initializeCalls)
	}
}

func TestRotationInheritsProjectWithoutCopyingHistory(t *testing.T) {
	for _, project := range []string{"", "project-cabinet"} {
		t.Run("project="+project, func(t *testing.T) {
			st := rotationStore(t)
			threads := newRotationThreads("old")
			old := threads.active["old"]
			old.ProjectID = project
			threads.active["old"] = old
			op := &Operator{Store: st, Threads: threads, Workspace: "/workspace", ProtectedMainTitle: testProtectedMainTitle}
			result, err := op.Rotate(context.Background(), "project-inheritance")
			if err != nil || !result.Committed {
				t.Fatalf("%+v: %v", result, err)
			}
			ref, _ := st.MainRef()
			fresh := threads.active[ref.ThreadID]
			if fresh.ProjectID != project || fresh.ForkedFromID != "" || fresh.SessionID != fresh.ID {
				t.Fatalf("fresh main contract: %+v", fresh)
			}
		})
	}
}

func TestRotationProjectMismatchKeepsOldMainAndResumes(t *testing.T) {
	for _, phase := range []string{"created", "precommit"} {
		t.Run(phase, func(t *testing.T) {
			st := rotationStore(t)
			threads := newRotationThreads("old")
			old := threads.active["old"]
			old.ProjectID = "cabinet"
			threads.active["old"] = old
			op := &Operator{Store: st, Threads: threads, Workspace: "/workspace", ProtectedMainTitle: testProtectedMainTitle}
			op.TestHook = func(at string) error {
				if at == phase {
					fresh := threads.active["fresh-b"]
					fresh.ProjectID = "wrong-project"
					threads.active["fresh-b"] = fresh
				}
				return nil
			}
			result, err := op.Rotate(context.Background(), "mismatch")
			ref, _ := st.MainRef()
			if err == nil || result.Committed || ref.ThreadID != "old" || ref.Generation != 1 {
				t.Fatalf("project mismatch changed main: %+v %+v %v", result, ref, err)
			}
			fresh := threads.active["fresh-b"]
			fresh.ProjectID = "cabinet"
			threads.active["fresh-b"] = fresh
			op.TestHook = nil
			result, err = op.Rotate(context.Background(), "mismatch")
			if err != nil || !result.Committed || threads.next != 1 {
				t.Fatalf("resume recreated thread: %+v %v", result, err)
			}
		})
	}
}

func TestRotationProjectSurvivesCrashAfterCreation(t *testing.T) {
	st := rotationStore(t)
	threads := newRotationThreads("old")
	old := threads.active["old"]
	old.ProjectID = "cabinet"
	threads.active["old"] = old
	op := &Operator{Store: st, Threads: threads, Workspace: "/workspace", ProtectedMainTitle: testProtectedMainTitle,
		TestHook: func(phase string) error {
			if phase == "created" {
				return errors.New("simulated stop")
			}
			return nil
		},
	}
	if _, err := op.Rotate(context.Background(), "project-crash"); err == nil {
		t.Fatal("missing simulated stop")
	}
	op.TestHook = nil
	result, err := op.Rotate(context.Background(), "project-crash")
	ref, _ := st.MainRef()
	if err != nil || !result.Committed || threads.next != 1 || threads.active[ref.ThreadID].ProjectID != "cabinet" {
		t.Fatalf("project lost on resume: %+v %v", result, err)
	}
}
