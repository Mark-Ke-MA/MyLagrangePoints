package maincontrol

import (
	"context"
	"fmt"
	"time"

	"codex-persona-router/internal/codexapp"
	"codex-persona-router/internal/store"
)

func (o *Operator) abortInitial(ctx context.Context, operationID, expectedPhase, threadID string) (RotationResult, error) {
	cleanupOK := o.deleteUnadopted(ctx, threadID)
	_ = o.Store.MarkMainInitializationAborted(operationID, expectedPhase, cleanupOK)
	return RotationResult{CleanupIncomplete: !cleanupOK}, fmt.Errorf("initial main verification failed")
}

// Initialize creates generation 1 for a store that has never had a protected
// main. Every externally uncertain boundary is journaled before the RPC. A
// retry with the same operation ID resumes only from a proven durable phase.
func (o *Operator) Initialize(ctx context.Context, operationID string, owners []store.OwnerBinding, endpoints []store.EndpointBinding) (RotationResult, error) {
	if operationID == "" {
		return RotationResult{}, fmt.Errorf("initialization request rejected")
	}
	if err := o.quiescent(time.Now()); err != nil {
		return RotationResult{}, err
	}
	record, _, err := o.Store.BeginMainInitialization(operationID)
	if err != nil {
		return RotationResult{}, fmt.Errorf("initialization record rejected")
	}
	for {
		switch record.Phase {
		case "init_complete":
			current, err := o.Store.MainRef()
			if err != nil || current.ThreadID != record.NewThreadID ||
				current.Generation != 1 {
				return RotationResult{}, fmt.Errorf("initial main verification failed")
			}
			if err := o.ensureMainName(ctx, record.NewThreadID); err != nil {
				return RotationResult{Committed: true}, err
			}
			return RotationResult{Committed: true}, nil
		case "init_committed":
			if err := o.ensureMainName(ctx, record.NewThreadID); err != nil {
				return RotationResult{Committed: true}, err
			}
			current, mainErr := o.Store.MainRef()
			state, stateErr := o.Threads.FreshInitializationState(ctx, record.NewThreadID)
			if mainErr != nil || current.ThreadID != record.NewThreadID ||
				current.Generation != 1 ||
				o.validateFresh(ctx, record.NewThreadID) != nil ||
				stateErr != nil || state != codexapp.FreshInitializationComplete ||
				o.Threads.ResumeThreadIdle(ctx, record.NewThreadID) != nil {
				return RotationResult{Committed: true}, fmt.Errorf("initial main verification incomplete")
			}
			if err := o.Store.CompleteMainInitialization(operationID); err != nil {
				return RotationResult{Committed: true}, fmt.Errorf("initial main completion persistence failed")
			}
			if err := o.hook("init_complete"); err != nil {
				return RotationResult{Committed: true}, err
			}
			return RotationResult{Committed: true}, nil
		case "init_aborted":
			return RotationResult{}, fmt.Errorf("initialization was aborted")
		case "init_aborted_cleanup_incomplete":
			if record.NewThreadID != "" &&
				!o.deleteUnadopted(ctx, record.NewThreadID) {
				return RotationResult{CleanupIncomplete: true}, fmt.Errorf("initialization cleanup incomplete")
			}
			if err := o.Store.MarkMainInitializationAborted(
				operationID, "init_aborted_cleanup_incomplete", true); err != nil {
				return RotationResult{CleanupIncomplete: true}, fmt.Errorf("initialization cleanup persistence failed")
			}
			return RotationResult{}, fmt.Errorf("initialization was aborted")
		case "init_creating":
			// The thread/start outcome is not safely inferable without a
			// persisted ID. Never issue another create for this operation.
			return RotationResult{}, ErrCreateUncertain
		case "init_prepared":
			if err := o.Store.AdvanceMainInitialization(
				operationID, "init_prepared", "init_creating", ""); err != nil {
				return RotationResult{}, fmt.Errorf("initialization phase persistence failed")
			}
			if err := o.hook("init_creating"); err != nil {
				return RotationResult{}, err
			}
			fresh, err := o.Threads.StartFreshThread(ctx, "")
			if err != nil {
				return RotationResult{}, ErrCreateUncertain
			}
			if err := o.Store.AdvanceMainInitialization(
				operationID, "init_creating", "init_created", fresh.ID); err != nil {
				return RotationResult{}, ErrCreateUncertain
			}
			if err := o.hook("init_created"); err != nil {
				return RotationResult{}, err
			}
		case "init_created":
			if err := o.validateFresh(ctx, record.NewThreadID); err != nil {
				return o.abortInitial(ctx, operationID, "init_created", record.NewThreadID)
			}
			if err := o.Store.AdvanceMainInitialization(
				operationID, "init_created", "init_initializing", ""); err != nil {
				return RotationResult{}, fmt.Errorf("initialization phase persistence failed")
			}
			if err := o.hook("init_initializing"); err != nil {
				return RotationResult{}, err
			}
		case "init_initializing":
			if err := o.Store.AdvanceMainInitialization(
				operationID, "init_initializing", "init_initialization_starting", ""); err != nil {
				return RotationResult{}, ErrInitializationUncertain
			}
			if err := o.hook("init_initialization_starting"); err != nil {
				return RotationResult{}, err
			}
			if err := o.Threads.InitializeFreshThread(ctx, record.NewThreadID); err != nil {
				return RotationResult{}, ErrInitializationUncertain
			}
			if err := o.Store.AdvanceMainInitialization(
				operationID, "init_initialization_starting", "init_initialized", ""); err != nil {
				return RotationResult{}, ErrInitializationUncertain
			}
			if err := o.hook("init_initialized"); err != nil {
				return RotationResult{}, err
			}
		case "init_initialization_starting":
			state, stateErr := o.Threads.FreshInitializationState(ctx, record.NewThreadID)
			if stateErr != nil {
				if o.candidateMissing(ctx, record.NewThreadID) {
					return o.abortInitial(ctx, operationID,
						"init_initialization_starting", record.NewThreadID)
				}
				return RotationResult{}, ErrInitializationUncertain
			}
			if state == codexapp.FreshInitializationAbsent ||
				state == codexapp.FreshInitializationInProgress {
				return RotationResult{}, ErrInitializationUncertain
			}
			if state != codexapp.FreshInitializationComplete {
				return o.abortInitial(ctx, operationID,
					"init_initialization_starting", record.NewThreadID)
			}
			if err := o.Store.AdvanceMainInitialization(
				operationID, "init_initialization_starting", "init_initialized", ""); err != nil {
				return RotationResult{}, ErrInitializationUncertain
			}
			if err := o.hook("init_initialized"); err != nil {
				return RotationResult{}, err
			}
		case "init_initialized":
			state, stateErr := o.Threads.FreshInitializationState(ctx, record.NewThreadID)
			if stateErr != nil {
				return RotationResult{}, ErrInitializationUncertain
			}
			if state != codexapp.FreshInitializationComplete ||
				o.Threads.ResumeThreadIdle(ctx, record.NewThreadID) != nil {
				return o.abortInitial(ctx, operationID, "init_initialized", record.NewThreadID)
			}
			if err := o.ensureMainName(ctx, record.NewThreadID); err != nil {
				return RotationResult{}, err
			}
			if err := o.hook("init_precommit"); err != nil {
				return RotationResult{}, err
			}
			if err := o.quiescent(time.Now()); err != nil {
				return RotationResult{}, err
			}
			next, err := o.Store.CommitInitialMain(
				operationID, record.NewThreadID, owners, endpoints)
			if err != nil || next.ThreadID != record.NewThreadID ||
				next.Generation != 1 {
				return RotationResult{}, fmt.Errorf("initial main commit failed")
			}
			if err := o.hook("init_committed"); err != nil {
				return RotationResult{Committed: true}, err
			}
		default:
			return RotationResult{}, fmt.Errorf("unknown initialization phase")
		}
		record, err = o.Store.Rotation(operationID)
		if err != nil {
			return RotationResult{}, fmt.Errorf("initialization record unavailable")
		}
	}
}
