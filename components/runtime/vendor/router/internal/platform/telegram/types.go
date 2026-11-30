package telegram

import (
	"context"
	"encoding/json"
	"errors"
	"time"

	"codex-persona-router/internal/model"
)

var (
	ErrUnauthorized = errors.New("telegram endpoint unauthorized")
	ErrMalformed    = errors.New("telegram update malformed")
	ErrTooLarge     = errors.New("telegram object exceeds policy")
	ErrUnsupported  = errors.New("telegram object unsupported")
)

// Acceptor is the only router capability exposed to the adapter. In
// particular, an adapter cannot resolve, create, or replace a thread.
type Acceptor interface {
	Accept(model.Inbound) (model.Job, error)
}

// Route is the minimal, content-free envelope supplied to Authorizer before
// message text, caption, or file metadata is decoded.
type Route struct {
	Account, User, Conversation, Topic string
}

// Binding is returned only after an endpoint has been authenticated. Persona
// and Owner are used by the common normalization policy.
type Binding struct {
	Persona, Owner string
}

type Authorizer interface {
	Authorize(context.Context, Route) (Binding, error)
}

// StaticBinding is a deliberately non-TOFU binding. Provisioning the expected
// owner and endpoint is an operator action; an arbitrary first sender can never
// claim an unpaired bot.
type StaticBinding struct {
	Account, Owner, Conversation, Topic, Persona string
}

type Checkpoint interface {
	Load(context.Context) (nextUpdateID int64, err error)
	Commit(ctx context.Context, nextUpdateID int64) error
}

type MediaStore interface {
	Put(data []byte, now time.Time) (path string, err error)
}

type wireUpdate struct {
	UpdateID int64           `json:"update_id"`
	Message  json.RawMessage `json:"message"`
}

type routeMessage struct {
	MessageID       int64 `json:"message_id"`
	MessageThreadID int64 `json:"message_thread_id"`
	From            *user `json:"from"`
	Chat            *chat `json:"chat"`
}

type message struct {
	MessageID       int64       `json:"message_id"`
	MessageThreadID int64       `json:"message_thread_id"`
	From            *user       `json:"from"`
	Chat            *chat       `json:"chat"`
	Text            string      `json:"text"`
	Caption         string      `json:"caption"`
	MediaGroupID    string      `json:"media_group_id"`
	Photo           []photoSize `json:"photo"`
	Document        *document   `json:"document"`
}

type user struct {
	ID int64 `json:"id"`
}
type chat struct {
	ID int64 `json:"id"`
}
type photoSize struct {
	FileID   string `json:"file_id"`
	Width    int    `json:"width"`
	Height   int    `json:"height"`
	FileSize int64  `json:"file_size"`
}
type document struct {
	FileID   string `json:"file_id"`
	FileName string `json:"file_name"`
	MIME     string `json:"mime_type"`
	FileSize int64  `json:"file_size"`
}

type deliveryTarget struct {
	ChatID  string `json:"chat_id"`
	Thread  string `json:"message_thread_id,omitempty"`
	ReplyTo int64  `json:"reply_to_message_id,omitempty"`
}

type attachment struct {
	FileID, MIME, Name string
	DeclaredSize       int64
	Image              bool
}
