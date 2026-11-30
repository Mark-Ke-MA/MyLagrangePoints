package feishu

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"strings"
	"time"

	lark "github.com/larksuite/oapi-sdk-go/v3"
	larkcore "github.com/larksuite/oapi-sdk-go/v3/core"
	"github.com/larksuite/oapi-sdk-go/v3/event/dispatcher"
	larkim "github.com/larksuite/oapi-sdk-go/v3/service/im/v1"
	larkws "github.com/larksuite/oapi-sdk-go/v3/ws"
)

type discardLogger struct{}

func (discardLogger) Debug(context.Context, ...interface{}) {}
func (discardLogger) Info(context.Context, ...interface{})  {}
func (discardLogger) Warn(context.Context, ...interface{})  {}
func (discardLogger) Error(context.Context, ...interface{}) {}

const officialHTTPResponseLimit = int64(20<<20) + 1

type boundedReadCloser struct {
	io.Reader
	io.Closer
}
type officialHTTPClient struct{ client *http.Client }

func newOfficialHTTPClient(transport http.RoundTripper) *officialHTTPClient {
	if transport == nil {
		transport = http.DefaultTransport
	}
	return &officialHTTPClient{client: &http.Client{
		Transport: transport,
		Timeout:   70 * time.Second,
		CheckRedirect: func(*http.Request, []*http.Request) error {
			return http.ErrUseLastResponse
		},
	}}
}
func (c *officialHTTPClient) Do(req *http.Request) (*http.Response, error) {
	if req == nil || req.URL == nil || req.URL.Scheme != "https" ||
		(req.URL.Hostname() != "open.feishu.cn" && req.URL.Hostname() != "accounts.feishu.cn") {
		return nil, fmt.Errorf("Feishu HTTP host rejected")
	}
	response, err := c.client.Do(req)
	if err != nil {
		return nil, err
	}
	if response.ContentLength > officialHTTPResponseLimit {
		response.Body.Close()
		return nil, fmt.Errorf("Feishu HTTP response exceeds limit")
	}
	response.Body = boundedReadCloser{
		Reader: io.LimitReader(response.Body, officialHTTPResponseLimit),
		Closer: response.Body,
	}
	return response, nil
}

// OfficialSDK is the only file coupled to the vendored Feishu SDK. Credentials
// remain memory-only, SDK logging is discarded, and HTTP is host/size bounded.
type OfficialSDK struct {
	appID, appSecret, account string
	api                       *lark.Client
}

func NewOfficialSDK(appID, appSecret, account string) (*OfficialSDK, error) {
	if appID == "" || appSecret == "" || account == "" {
		return nil, fmt.Errorf("incomplete Feishu SDK configuration")
	}
	api := lark.NewClient(appID, appSecret,
		lark.WithLogger(discardLogger{}),
		lark.WithLogLevel(larkcore.LogLevelError),
		lark.WithHttpClient(newOfficialHTTPClient(nil)),
	)
	return &OfficialSDK{appID: appID, appSecret: appSecret, account: account, api: api}, nil
}

func (o *OfficialSDK) Listen(ctx context.Context, handler func(context.Context, MessageEvent) error) error {
	if handler == nil {
		return fmt.Errorf("Feishu event handler missing")
	}
	type queuedEvent struct {
		ctx   context.Context
		event MessageEvent
		done  chan error
	}
	queue := make(chan queuedEvent, 256)
	events := dispatcher.NewEventDispatcher("", "").OnP2MessageReceiveV1(func(eventCtx context.Context, event *larkim.P2MessageReceiveV1) error {
		if event == nil || event.EventV2Base == nil || event.EventV2Base.Header == nil || event.Event == nil || event.Event.Message == nil || event.Event.Sender == nil || event.Event.Sender.SenderId == nil {
			return nil
		}
		message, sender := event.Event.Message, event.Event.Sender.SenderId
		if message.MessageId == nil || message.ChatId == nil || message.MessageType == nil || message.Content == nil || sender.OpenId == nil {
			return nil
		}
		topic := ""
		if message.ThreadId != nil {
			topic = *message.ThreadId
		}
		item := queuedEvent{
			ctx: eventCtx,
			event: MessageEvent{
				EventType: MessageReceiveV1, BotAccountID: o.account,
				EventID: event.EventV2Base.Header.EventID, MessageID: *message.MessageId,
				SenderOpenID: *sender.OpenId, ConversationID: *message.ChatId,
				TopicID: topic, MessageType: *message.MessageType, Content: []byte(*message.Content),
			},
			done: make(chan error, 1),
		}
		select {
		case queue <- item:
		case <-ctx.Done():
			return ctx.Err()
		default:
			return fmt.Errorf("Feishu event queue full")
		}
		select {
		case err := <-item.done:
			return err
		case <-ctx.Done():
			return ctx.Err()
		}
	})
	client := larkws.NewClient(o.appID, o.appSecret,
		larkws.WithEventHandler(events),
		larkws.WithLogger(discardLogger{}),
		larkws.WithLogLevel(larkcore.LogLevelError),
	)
	started := make(chan error, 1)
	go func() { started <- client.Start(ctx) }()
	defer client.Close()
	for {
		select {
		case item := <-queue:
			item.done <- handler(item.ctx, item.event)
		case err := <-started:
			if err == nil && ctx.Err() == nil {
				return fmt.Errorf("Feishu long connection stopped unexpectedly")
			}
			return err
		case <-ctx.Done():
			return ctx.Err()
		}
	}
}

func (o *OfficialSDK) DownloadImage(ctx context.Context, messageID, imageKey string, maxBytes int64) ([]byte, error) {
	if messageID == "" || imageKey == "" || maxBytes <= 0 || maxBytes >= officialHTTPResponseLimit {
		return nil, fmt.Errorf("invalid Feishu image request")
	}
	req := larkim.NewGetMessageResourceReqBuilder().MessageId(messageID).FileKey(imageKey).Type("image").Build()
	downloadCtx, cancel := context.WithTimeout(ctx, 45*time.Second)
	defer cancel()
	response, err := o.api.Im.MessageResource.Get(downloadCtx, req)
	if err != nil {
		return nil, errors.New("Feishu image transport failed")
	}
	if response == nil || !response.Success() || response.File == nil {
		return nil, errors.New("Feishu image request rejected")
	}
	raw, err := io.ReadAll(io.LimitReader(response.File, maxBytes+1))
	if err != nil {
		return nil, errors.New("Feishu image read failed")
	}
	if int64(len(raw)) > maxBytes {
		return nil, fmt.Errorf("Feishu image exceeds limit")
	}
	return raw, nil
}

func (o *OfficialSDK) SendText(ctx context.Context, conversationID, text, idempotencyKey string) (ReplyOutcome, error) {
	if conversationID == "" || idempotencyKey == "" || strings.TrimSpace(text) == "" {
		return ReplyOutcome{}, fmt.Errorf("invalid Feishu message")
	}
	content, err := json.Marshal(map[string]string{"text": text})
	if err != nil {
		return ReplyOutcome{}, err
	}
	defer func() {
		for i := range content {
			content[i] = 0
		}
	}()
	body := larkim.NewCreateMessageReqBodyBuilder().
		ReceiveId(conversationID).
		Content(string(content)).
		MsgType("text").
		Uuid(idempotencyKey).
		Build()
	req := larkim.NewCreateMessageReqBuilder().ReceiveIdType("chat_id").Body(body).Build()
	sendCtx, cancel := context.WithTimeout(ctx, 15*time.Second)
	defer cancel()
	response, err := o.api.Im.Message.Create(sendCtx, req)
	if err != nil {
		return ReplyOutcome{Submitted: true}, errors.New("Feishu message transport failed")
	}
	if response == nil || !response.Success() {
		return ReplyOutcome{Submitted: true}, errors.New("Feishu message rejected")
	}
	return ReplyOutcome{Submitted: true, Acknowledged: true}, nil
}

func (o *OfficialSDK) CreateMessageReaction(ctx context.Context, messageID, emojiType string) (string, error) {
	if messageID == "" || emojiType == "" {
		return "", fmt.Errorf("invalid Feishu reaction")
	}
	body := larkim.NewCreateMessageReactionReqBodyBuilder().
		ReactionType(larkim.NewEmojiBuilder().EmojiType(emojiType).Build()).
		Build()
	req := larkim.NewCreateMessageReactionReqBuilder().MessageId(messageID).Body(body).Build()
	response, err := o.api.Im.MessageReaction.Create(ctx, req)
	if err != nil || response == nil || !response.Success() || response.Data == nil || response.Data.ReactionId == nil || *response.Data.ReactionId == "" {
		return "", errors.New("Feishu reaction create failed")
	}
	return *response.Data.ReactionId, nil
}

func (o *OfficialSDK) DeleteMessageReaction(ctx context.Context, messageID, reactionID string) error {
	if messageID == "" || reactionID == "" {
		return fmt.Errorf("invalid Feishu reaction cleanup")
	}
	req := larkim.NewDeleteMessageReactionReqBuilder().MessageId(messageID).ReactionId(reactionID).Build()
	response, err := o.api.Im.MessageReaction.Delete(ctx, req)
	if err != nil || response == nil || !response.Success() {
		return errors.New("Feishu reaction cleanup failed")
	}
	return nil
}

// FindOwnMessageReaction closes the create-success/local-persist crash window.
// It is deliberately bounded and only matches the configured emoji created by
// this application identity.
func (o *OfficialSDK) FindOwnMessageReaction(ctx context.Context, messageID, emojiType string) (string, bool, error) {
	if messageID == "" || emojiType == "" {
		return "", false, fmt.Errorf("invalid Feishu reaction lookup")
	}
	req := larkim.NewListMessageReactionReqBuilder().
		MessageId(messageID).
		ReactionType(emojiType).
		PageSize(50).
		Limit(100).
		Build()
	iterator, err := o.api.Im.MessageReaction.ListByIterator(ctx, req)
	if err != nil {
		return "", false, errors.New("Feishu reaction lookup failed")
	}
	for {
		ok, item, err := iterator.Next()
		if err != nil {
			return "", false, errors.New("Feishu reaction lookup failed")
		}
		if !ok {
			return "", false, nil
		}
		if item == nil || item.ReactionId == nil || *item.ReactionId == "" ||
			item.Operator == nil || item.Operator.OperatorType == nil || item.Operator.OperatorId == nil {
			continue
		}
		if *item.Operator.OperatorType == "app" && *item.Operator.OperatorId == o.appID {
			return *item.ReactionId, true, nil
		}
	}
}
