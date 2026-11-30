package feishu

import (
	"context"
	"encoding/json"
	"fmt"
)

type ReactionAPI interface {
	CreateMessageReaction(context.Context, string, string) (string, error)
	DeleteMessageReaction(context.Context, string, string) error
	FindOwnMessageReaction(context.Context, string, string) (string, bool, error)
}

// Activity is enabled only after the configured emoji and create/list/delete
// permissions pass a live capability probe.
type Activity struct {
	API       ReactionAPI
	EmojiType string
}

var _ ReactionAPI = (*OfficialSDK)(nil)

func (a Activity) messageID(raw []byte) (string, error) {
	var target deliveryTarget
	if a.API == nil || a.EmojiType == "" || json.Unmarshal(raw, &target) != nil || target.ReplyTo == "" {
		return "", fmt.Errorf("feishu activity target invalid")
	}
	return target.ReplyTo, nil
}

func (a Activity) CreateReaction(ctx context.Context, raw []byte) ([]byte, error) {
	messageID, err := a.messageID(raw)
	if err != nil {
		return nil, err
	}
	id, err := a.API.CreateMessageReaction(ctx, messageID, a.EmojiType)
	if err != nil {
		return nil, err
	}
	if id == "" {
		return nil, fmt.Errorf("feishu reaction acknowledgement invalid")
	}
	return []byte(id), nil
}

func (a Activity) DeleteReaction(ctx context.Context, raw, reactionID []byte) error {
	messageID, err := a.messageID(raw)
	if err != nil || len(reactionID) == 0 {
		return fmt.Errorf("feishu reaction cleanup target invalid")
	}
	return a.API.DeleteMessageReaction(ctx, messageID, string(reactionID))
}

func (a Activity) FindOwnReaction(ctx context.Context, raw []byte) ([]byte, bool, error) {
	messageID, err := a.messageID(raw)
	if err != nil {
		return nil, false, err
	}
	id, found, err := a.API.FindOwnMessageReaction(ctx, messageID, a.EmojiType)
	return []byte(id), found, err
}
