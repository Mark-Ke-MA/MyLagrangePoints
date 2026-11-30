package telegram

import (
	"context"
	"encoding/json"
	"fmt"
)

// Activity uses Telegram's native ephemeral chat action. Telegram expires the
// action itself, so there is intentionally no stop/delete API.
type Activity struct{ API HTTPClient }

func (a Activity) Typing(ctx context.Context, raw []byte) error {
	var target deliveryTarget
	if json.Unmarshal(raw, &target) != nil || target.ChatID == "" {
		return fmt.Errorf("telegram activity target invalid")
	}
	req := map[string]any{"chat_id": target.ChatID, "action": "typing"}
	if target.Thread != "" {
		req["message_thread_id"] = target.Thread
	}
	return a.API.call(ctx, "sendChatAction", req, nil)
}
