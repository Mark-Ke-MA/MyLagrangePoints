package maincontrol

import (
	"context"
	"fmt"
	"time"
)

// AbortCreated ends a known, uncommitted creation attempt. It never creates a
// thread or changes the main alias. Later phases require separate inspection.
func (o *Operator) AbortCreated(ctx context.Context, operationID string) error {
	if err := o.quiescent(time.Now()); err != nil {
		return err
	}
	r, err := o.Store.Rotation(operationID)
	if err != nil {
		return err
	}
	main, err := o.Store.MainRef()
	if err != nil {
		return err
	}
	if r.OldThreadID != main.ThreadID || r.OldGeneration != main.Generation ||
		r.CommittedGeneration != 0 || r.NewThreadID == "" || r.NewThreadID == main.ThreadID {
		return fmt.Errorf("abort requires an uncommitted candidate for the current main")
	}
	if r.Phase == "aborted" {
		return nil
	}
	if r.Phase != "created" && r.Phase != "aborted_cleanup_incomplete" {
		return fmt.Errorf("abort requires created phase")
	}
	cleaned := o.deleteUnadopted(ctx, r.NewThreadID)
	if err := o.Store.MarkRotationAborted(operationID, r.Phase, cleaned); err != nil {
		return err
	}
	if !cleaned {
		return fmt.Errorf("candidate cleanup incomplete")
	}
	return nil
}
