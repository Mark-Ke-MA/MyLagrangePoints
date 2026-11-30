package maincontrol

import (
	"context"
	"testing"

	"codex-persona-router/internal/codexapp"
)

func TestAbortCreatedPreservesMainAndCleansCandidate(t *testing.T) {
	for _, missing := range []bool{false, true} {
		st := rotationStore(t)
		f := newRotationThreads("old")
		ref, _ := st.MainRef()
		if _, _, err := st.BeginRotation("abort-test", ref); err != nil {
			t.Fatal(err)
		}
		if err := st.AdvanceRotation("abort-test", "prepared", "created", "candidate"); err != nil {
			t.Fatal(err)
		}
		if !missing {
			f.active["candidate"] = codexapp.ThreadSummary{ID: "candidate"}
		} else {
			f.deleteFail["candidate"] = true
		}
		op := &Operator{Store: st, Threads: f}
		for i := 0; i < 2; i++ {
			if err := op.AbortCreated(context.Background(), "abort-test"); err != nil {
				t.Fatal(err)
			}
		}
		after, _ := st.MainRef()
		r, _ := st.Rotation("abort-test")
		if after != ref || r.Phase != "aborted" || len(f.active) != 1 || f.next != 0 || f.initializeCalls != 0 {
			t.Fatal("abort changed main or retained candidate")
		}
	}
}

func TestAbortCreatedRejectsLaterPhaseAndRetainsCleanupFailure(t *testing.T) {
	st := rotationStore(t)
	f := newRotationThreads("old")
	ref, _ := st.MainRef()
	st.BeginRotation("abort-test", ref)
	st.AdvanceRotation("abort-test", "prepared", "initializing", "candidate")
	f.active["candidate"] = codexapp.ThreadSummary{ID: "candidate"}
	op := &Operator{Store: st, Threads: f}
	if err := op.AbortCreated(context.Background(), "abort-test"); err == nil {
		t.Fatal("accepted later phase")
	}
	st.AdvanceRotation("abort-test", "initializing", "created", "")
	f.deleteFail["candidate"] = true
	if err := op.AbortCreated(context.Background(), "abort-test"); err == nil {
		t.Fatal("ignored cleanup failure")
	}
	r, _ := st.Rotation("abort-test")
	if r.Phase != "aborted_cleanup_incomplete" {
		t.Fatal(r)
	}
	f.deleteFail["candidate"] = false
	if err := op.AbortCreated(context.Background(), "abort-test"); err != nil {
		t.Fatal(err)
	}
}
