package telegram

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"unicode/utf8"

	"codex-persona-router/internal/model"
)

const telegramMessageRunes = 4096

type Delivery struct {
	API HTTPClient
}

func (d Delivery) Send(ctx context.Context, job model.Job) error {
	var target deliveryTarget
	if json.Unmarshal(job.DeliveryTarget, &target) != nil || target.ChatID == "" || !utf8.Valid(job.Result) {
		return fmt.Errorf("telegram delivery target or result invalid")
	}
	chunks := ChunkText(string(job.Result), telegramMessageRunes)
	if len(chunks) == 0 {
		chunks = []string{"(empty response)"}
	}
	acknowledged := 0
	for _, chunk := range chunks {
		req := map[string]any{"chat_id": target.ChatID, "text": chunk}
		if target.Thread != "" {
			req["message_thread_id"] = target.Thread
		}
		var result struct {
			MessageID int64 `json:"message_id"`
		}
		err := d.API.call(ctx, "sendMessage", req, &result)
		if err != nil {
			// net/http cannot certify that zero request bytes reached Telegram.
			// A transport failure or malformed success acknowledgment is thus
			// uncertain; explicit HTTP/API rejection is retryable.
			if errors.Is(err, errDefiniteTelegramFailure) {
				if acknowledged > 0 {
					return &model.DeliveryUncertainError{Err: errors.New("telegram multipart delivery partially acknowledged")}
				}
				return err
			}
			return &model.DeliveryUncertainError{Err: err}
		}
		if result.MessageID == 0 {
			return &model.DeliveryUncertainError{Err: errors.New("telegram delivery acknowledgment invalid")}
		}
		acknowledged++
	}
	return nil
}

func ChunkText(text string, maxRunes int) []string {
	if maxRunes <= 0 || text == "" {
		return nil
	}
	runes := []rune(text)
	var out []string
	for len(runes) > maxRunes {
		cut := maxRunes
		for i := maxRunes; i > maxRunes/2; i-- {
			if runes[i-1] == '\n' {
				cut = i
				break
			}
		}
		out = append(out, string(runes[:cut]))
		runes = runes[cut:]
	}
	if len(runes) > 0 {
		out = append(out, string(runes))
	}
	return out
}
