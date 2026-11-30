package maincontrol

import (
	"context"
	"errors"
	"fmt"
	"time"

	"codex-persona-router/internal/codexapp"
	"codex-persona-router/internal/model"
	"codex-persona-router/internal/store"
)

var (
	ErrDataPlaneBusy           = errors.New("data plane is not quiescent")
	ErrCreateUncertain         = errors.New("fresh thread creation outcome uncertain")
	ErrInitializationUncertain = errors.New("fresh thread initialization outcome uncertain")
)

type RotationThreads interface {
	StartFreshThread(context.Context, string) (codexapp.ThreadSummary, error)
	InitializeFreshThread(context.Context, string) error
	FreshInitializationState(context.Context, string) (codexapp.FreshInitializationState, error)
	ReadThread(context.Context, string) (codexapp.ThreadSummary, error)
	SetThreadName(context.Context, string, string) error
	ResumeThreadIdle(context.Context, string) error
	ArchiveThread(context.Context, string) error
	DeleteThread(context.Context, string) error
	UnarchiveThread(context.Context, string) error
	ArchivedContains(context.Context, string) (bool, error)
	ActiveContains(context.Context, string) (bool, error)
}

type RotationResult struct {
	Committed, RolledBack, CleanupIncomplete bool
}

type Operator struct {
	Store              *store.Store
	Threads            RotationThreads
	Workspace          string
	ProtectedMainTitle string
	// FreshValidationTimeout allows a just-created root thread to settle before
	// it is rejected. The thread/start response is still validated before its
	// identifier is persisted; this retry only covers immediately following
	// thread/read observations. A fresh empty root has no rollout path yet, so
	// installed Codex 0.146.0 rejects thread/resume even while read reports idle.
	FreshValidationTimeout time.Duration
	FreshValidationPoll    time.Duration
	// TestHook runs only in tests to simulate a process stop after a durable
	// phase boundary. Production assembly leaves it nil.
	TestHook func(string) error
}

func (o *Operator) hook(phase string) error {
	if o.TestHook != nil {
		return o.TestHook(phase)
	}
	return nil
}

func (o *Operator) quiescent(now time.Time) error {
	if o.Store == nil || o.Threads == nil {
		return fmt.Errorf("main control unavailable")
	}
	ok, err := o.Store.ControlPlaneQuiescent(now)
	if err != nil {
		return fmt.Errorf("main control state unavailable")
	}
	if !ok {
		return ErrDataPlaneBusy
	}
	return nil
}

func (o *Operator) validateFresh(ctx context.Context, threadID string) error {
	timeout := o.FreshValidationTimeout
	if timeout <= 0 {
		timeout = 5 * time.Second
	}
	poll := o.FreshValidationPoll
	if poll <= 0 {
		poll = 100 * time.Millisecond
	}
	deadline := time.Now().Add(timeout)
	for {
		summary, err := o.Threads.ReadThread(ctx, threadID)
		valid := err == nil && summary.ID == threadID && !summary.Ephemeral &&
			summary.ForkedFromID == "" && summary.SessionID != "" &&
			summary.SessionID == summary.ID &&
			(summary.Cwd == "" || o.Workspace == "" || summary.Cwd == o.Workspace) &&
			summary.Status == "idle"
		if valid {
			return nil
		}
		if time.Now().Add(poll).After(deadline) {
			return fmt.Errorf("fresh main verification failed")
		}
		timer := time.NewTimer(poll)
		select {
		case <-ctx.Done():
			timer.Stop()
			return fmt.Errorf("fresh main verification failed")
		case <-timer.C:
		}
	}
}

func (o *Operator) ensureMainName(ctx context.Context, threadID string) error {
	if threadID == "" || !ValidProtectedMainTitle(o.ProtectedMainTitle) ||
		o.Threads.SetThreadName(ctx, threadID, o.ProtectedMainTitle) != nil {
		return fmt.Errorf("protected main naming failed")
	}
	return nil
}

func (o *Operator) archiveConfirmed(ctx context.Context, threadID string) bool {
	if err := o.Threads.ArchiveThread(ctx, threadID); err == nil {
		return true
	}
	archived, err := o.Threads.ArchivedContains(ctx, threadID)
	return err == nil && archived
}

func (o *Operator) deleteUnadopted(ctx context.Context, threadID string) bool {
	if threadID == "" {
		return true
	}
	if o.Threads.DeleteThread(ctx, threadID) == nil {
		return true
	}
	return o.candidateMissing(ctx, threadID)
}

func (o *Operator) candidateMissing(ctx context.Context, threadID string) bool {
	if threadID == "" {
		return true
	}
	if _, err := o.Threads.ReadThread(ctx, threadID); err == nil {
		return false
	}
	active, activeErr := o.Threads.ActiveContains(ctx, threadID)
	archived, archivedErr := o.Threads.ArchivedContains(ctx, threadID)
	return activeErr == nil && archivedErr == nil && !active && !archived
}

func (o *Operator) abortFresh(ctx context.Context, operationID, expectedPhase, threadID string) (RotationResult, error) {
	cleanupOK := o.deleteUnadopted(ctx, threadID)
	_ = o.Store.MarkRotationAborted(operationID, expectedPhase, cleanupOK)
	return RotationResult{CleanupIncomplete: !cleanupOK}, fmt.Errorf("fresh main verification failed")
}

func (o *Operator) Rotate(ctx context.Context, operationID string) (RotationResult, error) {
	if operationID == "" {
		return RotationResult{}, fmt.Errorf("rotation request rejected")
	}
	if err := o.quiescent(time.Now()); err != nil {
		return RotationResult{}, err
	}
	current, err := o.Store.MainRef()
	if err != nil {
		return RotationResult{}, fmt.Errorf("protected main unavailable")
	}
	record, created, err := o.Store.BeginRotation(operationID, current)
	if err != nil {
		return RotationResult{}, fmt.Errorf("rotation record rejected")
	}
	if !created && record.OldThreadID != current.ThreadID &&
		record.NewThreadID != current.ThreadID {
		return RotationResult{}, fmt.Errorf("rotation operation conflicts with current main")
	}
	for {
		switch record.Phase {
		case "complete":
			if err := o.ensureMainName(ctx, record.NewThreadID); err != nil {
				return RotationResult{Committed: true}, err
			}
			return RotationResult{Committed: true}, nil
		case "cleanup_incomplete":
			if err := o.ensureMainName(ctx, record.NewThreadID); err != nil {
				return RotationResult{Committed: true, CleanupIncomplete: true}, err
			}
			if !o.archiveConfirmed(ctx, record.OldThreadID) {
				return RotationResult{Committed: true, CleanupIncomplete: true}, nil
			}
			if err := o.Store.MarkRotationCleanup(operationID, "cleanup_incomplete", true); err != nil {
				return RotationResult{Committed: true, CleanupIncomplete: true}, nil
			}
			return RotationResult{Committed: true}, nil
		case "rolled_back":
			return RotationResult{RolledBack: true}, nil
		case "rollback_cleanup_incomplete":
			if !o.archiveConfirmed(ctx, record.NewThreadID) {
				return RotationResult{RolledBack: true, CleanupIncomplete: true}, nil
			}
			if err := o.Store.MarkRollbackCleanupComplete(operationID); err != nil {
				return RotationResult{RolledBack: true, CleanupIncomplete: true}, nil
			}
			return RotationResult{RolledBack: true}, nil
		case "aborted":
			return RotationResult{}, fmt.Errorf("rotation was aborted")
		case "aborted_cleanup_incomplete":
			if record.NewThreadID != "" {
				if !o.deleteUnadopted(ctx, record.NewThreadID) {
					return RotationResult{CleanupIncomplete: true}, fmt.Errorf("rotation cleanup incomplete")
				}
			}
			if err := o.Store.MarkRotationAborted(operationID, "aborted_cleanup_incomplete", true); err != nil {
				return RotationResult{CleanupIncomplete: true}, fmt.Errorf("rotation cleanup persistence failed")
			}
			return RotationResult{}, fmt.Errorf("rotation was aborted")
		case "creating":
			// A crash or lost RPC response after thread/start cannot be
			// distinguished from a successful unpersisted create. Never issue a
			// second start automatically.
			return RotationResult{}, ErrCreateUncertain
		case "prepared":
			if err := o.Threads.ResumeThreadIdle(ctx, record.OldThreadID); err != nil {
				return RotationResult{}, ErrDataPlaneBusy
			}
			previous, err := o.Threads.ReadThread(ctx, record.OldThreadID)
			if err != nil {
				return RotationResult{}, fmt.Errorf("previous main project unavailable: %w", err)
			}
			if err := o.Store.AdvanceRotation(operationID, "prepared", "creating", ""); err != nil {
				return RotationResult{}, fmt.Errorf("rotation phase persistence failed")
			}
			if err := o.hook("creating"); err != nil {
				return RotationResult{}, err
			}
			fresh, err := o.Threads.StartFreshThread(ctx, previous.ProjectID)
			if err != nil {
				return RotationResult{}, ErrCreateUncertain
			}
			if err := o.Store.AdvanceRotation(operationID, "creating", "created", fresh.ID); err != nil {
				return RotationResult{}, ErrCreateUncertain
			}
			if fresh.ProjectID != previous.ProjectID {
				return o.abortFresh(ctx, operationID, "created", fresh.ID)
			}
			if err := o.hook("created"); err != nil {
				return RotationResult{}, err
			}
		case "created":
			// The creation response carries the requested project, but thread/read
			// may omit it until initialization persists the transcript.
			if err := o.validateFresh(ctx, record.NewThreadID); err != nil {
				return o.abortFresh(ctx, operationID, "created", record.NewThreadID)
			}
			if err := o.Store.AdvanceRotation(operationID, "created", "initializing", ""); err != nil {
				return RotationResult{}, fmt.Errorf("rotation phase persistence failed")
			}
			if err := o.hook("initializing"); err != nil {
				return RotationResult{}, err
			}
		case "initializing":
			if err := o.Store.AdvanceRotation(operationID, "initializing", "initialization_starting", ""); err != nil {
				return RotationResult{}, ErrInitializationUncertain
			}
			if err := o.hook("initialization_starting"); err != nil {
				return RotationResult{}, err
			}
			if err := o.Threads.InitializeFreshThread(ctx, record.NewThreadID); err != nil {
				return RotationResult{}, ErrInitializationUncertain
			}
			if err := o.Store.AdvanceRotation(operationID, "initialization_starting", "initialized", ""); err != nil {
				return RotationResult{}, ErrInitializationUncertain
			}
			if err := o.hook("initialized"); err != nil {
				return RotationResult{}, err
			}
		case "initialization_starting":
			state, stateErr := o.Threads.FreshInitializationState(ctx, record.NewThreadID)
			if stateErr != nil {
				if o.candidateMissing(ctx, record.NewThreadID) {
					return o.abortFresh(ctx, operationID, "initialization_starting", record.NewThreadID)
				}
				return RotationResult{}, ErrInitializationUncertain
			}
			if state == codexapp.FreshInitializationAbsent ||
				state == codexapp.FreshInitializationInProgress {
				return RotationResult{}, ErrInitializationUncertain
			}
			if state != codexapp.FreshInitializationComplete {
				return o.abortFresh(ctx, operationID, "initialization_starting", record.NewThreadID)
			}
			if err := o.Store.AdvanceRotation(operationID, "initialization_starting", "initialized", ""); err != nil {
				return RotationResult{}, ErrInitializationUncertain
			}
			if err := o.hook("initialized"); err != nil {
				return RotationResult{}, err
			}
		case "initialized":
			if err := o.validateProjectInheritance(ctx, record.OldThreadID, record.NewThreadID); err != nil {
				return RotationResult{}, err
			}
			state, stateErr := o.Threads.FreshInitializationState(ctx, record.NewThreadID)
			if stateErr != nil {
				return RotationResult{}, ErrInitializationUncertain
			}
			if state != codexapp.FreshInitializationComplete ||
				o.Threads.ResumeThreadIdle(ctx, record.NewThreadID) != nil {
				return o.abortFresh(ctx, operationID, "initialized", record.NewThreadID)
			}
			if err := o.ensureMainName(ctx, record.NewThreadID); err != nil {
				return RotationResult{}, err
			}
			// Recheck the old GUI surface and every durable data-plane
			// dimension immediately before CAS. The operator's canonical
			// connection installs the same ExternalObserver as Router, so a GUI
			// turn that starts during rotation becomes a durable lease.
			if err := o.Threads.ResumeThreadIdle(ctx, record.OldThreadID); err != nil {
				return RotationResult{}, ErrDataPlaneBusy
			}
			if err := o.hook("precommit"); err != nil {
				return RotationResult{}, err
			}
			if err := o.quiescent(time.Now()); err != nil {
				return RotationResult{}, err
			}
			current, err := o.Store.MainRef()
			if err != nil {
				return RotationResult{}, fmt.Errorf("protected main unavailable")
			}
			if current.ThreadID == record.NewThreadID && current.Generation == record.OldGeneration+1 {
				return RotationResult{}, fmt.Errorf("rotation transaction state rejected")
			}
			if err := o.validateProjectInheritance(ctx, record.OldThreadID, record.NewThreadID); err != nil {
				return RotationResult{}, err
			}
			next, err := o.Store.CommitMainRotation(operationID,
				model.MainRef{ThreadID: record.OldThreadID, Generation: record.OldGeneration},
				record.NewThreadID)
			if err != nil || next.ThreadID != record.NewThreadID {
				return RotationResult{}, fmt.Errorf("protected main CAS failed")
			}
			if err := o.hook("committed"); err != nil {
				return RotationResult{}, err
			}
		case "committed":
			if err := o.ensureMainName(ctx, record.NewThreadID); err != nil {
				return RotationResult{Committed: true}, err
			}
			current, err := o.Store.MainRef()
			initializationState, initializationErr := o.Threads.FreshInitializationState(ctx, record.NewThreadID)
			if err != nil || current.ThreadID != record.NewThreadID ||
				current.Generation != record.CommittedGeneration ||
				o.validateFresh(ctx, record.NewThreadID) != nil ||
				initializationErr != nil || initializationState != codexapp.FreshInitializationComplete ||
				o.Threads.ResumeThreadIdle(ctx, record.NewThreadID) != nil {
				return o.rollbackAfterFailedVerification(ctx, record)
			}
			if err := o.Store.AdvanceRotation(operationID, "committed", "verified", ""); err != nil {
				return RotationResult{Committed: true}, fmt.Errorf("rotation verification persistence failed")
			}
			if err := o.hook("verified"); err != nil {
				return RotationResult{Committed: true}, err
			}
		case "verified":
			if err := o.ensureMainName(ctx, record.NewThreadID); err != nil {
				return RotationResult{Committed: true}, err
			}
			current, err := o.Store.MainRef()
			if err != nil || current.ThreadID != record.NewThreadID ||
				current.Generation != record.CommittedGeneration {
				return RotationResult{}, fmt.Errorf("protected main verification failed")
			}
			if !o.archiveConfirmed(ctx, record.OldThreadID) {
				_ = o.Store.MarkRotationCleanup(operationID, "verified", false)
				return RotationResult{Committed: true, CleanupIncomplete: true}, nil
			}
			if err := o.Store.MarkRotationCleanup(operationID, "verified", true); err != nil {
				return RotationResult{Committed: true, CleanupIncomplete: true}, nil
			}
			if err := o.hook("complete"); err != nil {
				return RotationResult{Committed: true}, err
			}
			return RotationResult{Committed: true}, nil
		default:
			return RotationResult{}, fmt.Errorf("unknown rotation phase")
		}
		record, err = o.Store.Rotation(operationID)
		if err != nil {
			return RotationResult{}, fmt.Errorf("rotation record unavailable")
		}
	}
}

func (o *Operator) rollbackAfterFailedVerification(ctx context.Context, record model.Rotation) (RotationResult, error) {
	archived, _ := o.Threads.ArchivedContains(ctx, record.OldThreadID)
	if archived {
		if err := o.Threads.UnarchiveThread(ctx, record.OldThreadID); err != nil {
			return RotationResult{Committed: true}, fmt.Errorf("rotation rollback blocked")
		}
	}
	if err := o.Threads.ResumeThreadIdle(ctx, record.OldThreadID); err != nil {
		return RotationResult{Committed: true}, fmt.Errorf("rotation rollback blocked")
	}
	if _, err := o.Store.RollbackMainRotation(record.OperationID); err != nil {
		return RotationResult{Committed: true}, fmt.Errorf("rotation rollback CAS failed")
	}
	if !o.archiveConfirmed(ctx, record.NewThreadID) {
		_ = o.Store.MarkRollbackCleanupIncomplete(record.OperationID)
		return RotationResult{RolledBack: true, CleanupIncomplete: true}, fmt.Errorf("rotation rolled back with cleanup incomplete")
	}
	return RotationResult{RolledBack: true}, fmt.Errorf("rotation rolled back")
}

func (o *Operator) Rollback(ctx context.Context, operationID string) (RotationResult, error) {
	if err := o.quiescent(time.Now()); err != nil {
		return RotationResult{}, err
	}
	record, err := o.Store.Rotation(operationID)
	if err != nil {
		return RotationResult{}, fmt.Errorf("rotation record unavailable")
	}
	if record.Phase == "rolled_back" {
		return RotationResult{RolledBack: true}, nil
	}
	if record.Phase == "rollback_cleanup_incomplete" {
		if !o.archiveConfirmed(ctx, record.NewThreadID) {
			return RotationResult{RolledBack: true, CleanupIncomplete: true}, nil
		}
		if err := o.Store.MarkRollbackCleanupComplete(operationID); err != nil {
			return RotationResult{RolledBack: true, CleanupIncomplete: true}, nil
		}
		return RotationResult{RolledBack: true}, nil
	}
	archived, _ := o.Threads.ArchivedContains(ctx, record.OldThreadID)
	if archived {
		if err := o.Threads.UnarchiveThread(ctx, record.OldThreadID); err != nil {
			return RotationResult{}, fmt.Errorf("rollback restore failed")
		}
	}
	if err := o.Threads.ResumeThreadIdle(ctx, record.OldThreadID); err != nil {
		return RotationResult{}, ErrDataPlaneBusy
	}
	if _, err := o.Store.RollbackMainRotation(operationID); err != nil {
		return RotationResult{}, fmt.Errorf("rollback CAS failed")
	}
	if !o.archiveConfirmed(ctx, record.NewThreadID) {
		_ = o.Store.MarkRollbackCleanupIncomplete(operationID)
		return RotationResult{RolledBack: true, CleanupIncomplete: true}, nil
	}
	return RotationResult{RolledBack: true}, nil
}

// Project membership belongs to app-server, separately from the working directory.
// A failed check leaves the journal resumable and the old main binding intact.
func (o *Operator) validateProjectInheritance(ctx context.Context, oldID, newID string) error {
	old, err := o.Threads.ReadThread(ctx, oldID)
	if err != nil {
		return fmt.Errorf("previous main project unavailable: %w", err)
	}
	fresh, err := o.Threads.ReadThread(ctx, newID)
	if err != nil {
		return fmt.Errorf("new main project unavailable: %w", err)
	}
	if fresh.ProjectID != old.ProjectID {
		return fmt.Errorf("new main project differs from previous main")
	}
	return nil
}
