package main

import (
	"codex-persona-router/internal/activity"
	"codex-persona-router/internal/codexapp"
	"codex-persona-router/internal/health"
	"codex-persona-router/internal/maincontrol"
	"codex-persona-router/internal/mainhistory"
	"codex-persona-router/internal/media"
	"codex-persona-router/internal/model"
	"codex-persona-router/internal/platform/feishu"
	"codex-persona-router/internal/platform/telegram"
	"codex-persona-router/internal/router"
	"codex-persona-router/internal/securefs"
	"codex-persona-router/internal/service"
	"codex-persona-router/internal/store"
	"context"
	"encoding/json"
	"fmt"
	"path/filepath"
	"strings"
	"sync"
	"time"
)

const (
	mediaQuota               = int64(256 << 20)
	mediaFileLimit           = int64(20 << 20)
	mediaTTL                 = 24 * time.Hour
	platformTurnTimeout      = 20 * time.Minute
	platformActivityLifetime = platformTurnTimeout + time.Minute
)

type acceptProxy struct{ target *router.Router }

func (p *acceptProxy) Accept(in model.Inbound) (model.Job, error) {
	if p.target == nil {
		return model.Job{}, fmt.Errorf("router unavailable")
	}
	return p.target.Accept(in)
}

type drainLifetimeCodex interface {
	router.Codex
	Probe(context.Context) error
	ReadThread(context.Context, string) (codexapp.ThreadSummary, error)
	SetThreadName(context.Context, string, string) error
	ArchivedContains(context.Context, string) (bool, error)
	UnarchiveThread(context.Context, string) error
	ArchiveThread(context.Context, string) error
	ResumeThreadIdle(context.Context, string) error
	Close()
}

func openDrainLifetimeCodex(parent context.Context, factory func(context.Context) (drainLifetimeCodex, error)) (drainLifetimeCodex, func(), error) {
	clientCtx, cancelClient := context.WithCancel(context.WithoutCancel(parent))
	client, err := factory(clientCtx)
	if err != nil {
		cancelClient()
		return nil, nil, err
	}
	var stopOnce sync.Once
	stop := func() {
		stopOnce.Do(func() {
			cancelClient()
			client.Close()
		})
	}
	return client, stop, nil
}

type telegramConfig struct {
	TokenFile      string `json:"token_file"`
	Account        string `json:"account"`
	Owner          string `json:"owner"`
	Conversation   string `json:"conversation"`
	Topic          string `json:"topic,omitempty"`
	CheckpointFile string `json:"checkpoint_file"`
	TypingEnabled  bool   `json:"typing_enabled,omitempty"`
}

type feishuConfig struct {
	AppIDFile                 string `json:"app_id_file"`
	AppSecretFile             string `json:"app_secret_file"`
	BotAccount                string `json:"bot_account"`
	Owner                     string `json:"owner"`
	Conversation              string `json:"conversation"`
	Topic                     string `json:"topic,omitempty"`
	ProcessingReactionEnabled bool   `json:"processing_reaction_enabled,omitempty"`
	ProcessingEmoji           string `json:"processing_emoji,omitempty"`
}

func serveCandidate(ctx context.Context, cfg config, st *store.Store) error {
	mediaStore, err := media.NewWithLedger(cfg.MediaDir, mediaQuota, mediaFileLimit, mediaTTL, st)
	if err != nil {
		return err
	}
	proxy := &acceptProxy{}
	var platformAdapters []service.Adapter
	var telegramActivity activity.Telegram
	var feishuActivity activity.Feishu

	if cfg.TelegramConfigFile != "" {
		adapter, indicator, err := assembleTelegram(cfg, st, proxy, mediaStore)
		if err != nil {
			return err
		}
		platformAdapters = append(platformAdapters, adapter)
		telegramActivity = indicator
	}
	if cfg.FeishuConfigFile != "" {
		adapter, indicator, err := assembleFeishu(cfg, st, proxy, mediaStore)
		if err != nil {
			return err
		}
		platformAdapters = append(platformAdapters, adapter)
		feishuActivity = indicator
	}
	if !platformAssemblyAllowed(cfg.PlatformMode, len(platformAdapters)) {
		return fmt.Errorf("no platform adapter configured")
	}
	delivery, err := service.NewDeliveryMux(platformAdapters)
	if err != nil {
		return err
	}
	observer := router.ExternalObserver{Store: st, TTL: 10 * time.Minute}
	lifecycleSignals := maincontrol.NewSignals()
	codex, stopCodex, err := openDrainLifetimeCodex(ctx, func(clientCtx context.Context) (drainLifetimeCodex, error) {
		return codexapp.New(clientCtx, codexapp.Config{
			CodexHome: cfg.CodexHome, Workspace: cfg.Workspace,
			PermissionProfile: cfg.PermissionProfile, MainApprovalPolicy: cfg.MainApprovalPolicy,
			PlatformApprovalPolicy: cfg.PlatformApproval, RuntimeWorkspaceRoots: cfg.RuntimeRoots,
			ServiceName:      "codex_persona_router",
			DefaultMainModel: cfg.DefaultMainModel, DefaultMainEffort: cfg.DefaultMainEffort,
			DefaultMainServiceTier: cfg.DefaultMainTier,
			ResponseTimeout:        platformTurnTimeout, MaxPending: 256,
			External: observer, Lifecycle: lifecycleSignals,
		})
	})
	if err != nil {
		return err
	}
	defer stopCodex()
	healthServer := health.New(cfg.HealthSocket, st.Counts)
	historyServer := mainhistory.New(cfg.HistorySocket, st)
	guardian := &maincontrol.Guardian{
		Aliases: st, Threads: codex, Signals: lifecycleSignals,
		ProtectedMainTitle: cfg.ProtectedMainTitle,
		Ready: func(ready bool) {
			healthServer.SetReady(ready)
			historyServer.SetReady(ready)
		},
	}
	core := router.New(st, maincontrol.GuardedTurner{Guardian: guardian, Next: codex}, delivery, "router-"+cfg.Persona, 1)
	core.SetMedia(mediaStore)
	core.SetActivityTTL(platformActivityLifetime)
	var activityPlatforms []string
	if telegramActivity != nil {
		activityPlatforms = append(activityPlatforms, "telegram")
	}
	if feishuActivity != nil {
		activityPlatforms = append(activityPlatforms, "feishu")
	}
	core.SetActivity(&activity.Manager{Store: st, Telegram: telegramActivity, Feishu: feishuActivity}, activityPlatforms...)
	proxy.target = core
	svc := service.Service{Router: core, Health: healthServer, History: historyServer, Adapters: platformAdapters, Probe: guardian.Ensure}

	serviceCtx, cancel := context.WithCancel(ctx)
	defer cancel()
	auxErr := make(chan error, 1)
	go maintainMedia(serviceCtx, mediaStore, auxErr)
	go guardian.Run(serviceCtx)
	runErr := make(chan error, 1)
	go func() { runErr <- svc.Run(serviceCtx) }()
	select {
	case err := <-runErr:
		cancel()
		return err
	case err := <-auxErr:
		cancel()
		core.Drain()
		<-runErr
		return err
	case <-ctx.Done():
		cancel()
		return <-runErr
	}
}

func platformAssemblyAllowed(mode string, adapters int) bool {
	return adapters > 0 || mode == "gui-only"
}

func maintainMedia(ctx context.Context, mediaStore *media.Store, errs chan<- error) {
	sweep := time.NewTicker(time.Minute)
	defer sweep.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case now := <-sweep.C:
			if err := mediaStore.Sweep(now); err != nil {
				select {
				case errs <- err:
				default:
				}
				return
			}
		}
	}
}

func assembleTelegram(cfg config, st *store.Store, proxy *acceptProxy, mediaStore *media.Store) (service.Adapter, activity.Telegram, error) {
	var tc telegramConfig
	if err := loadPrivateJSON(cfg.TelegramConfigFile, &tc); err != nil {
		return nil, nil, err
	}
	if tc.Account == "" || tc.Owner == "" || tc.Conversation == "" ||
		!privateAbsolute(tc.TokenFile) || !privateAbsolute(tc.CheckpointFile) ||
		!within(cfg.StateDir, tc.CheckpointFile) {
		return nil, nil, fmt.Errorf("telegram configuration rejected")
	}
	if err := verifyRuntimeBinding(st, "telegram", tc.Account, tc.Owner, tc.Conversation, tc.Topic); err != nil {
		return nil, nil, err
	}
	token, err := securefs.LoadPrivate(tc.TokenFile)
	if err != nil {
		return nil, nil, err
	}
	api, err := telegram.NewOfficialHTTPClient(strings.TrimSpace(string(token)))
	securefs.Zero(token)
	if err != nil {
		return nil, nil, err
	}
	checkpoint, err := telegram.NewFileCheckpoint(tc.CheckpointFile)
	if err != nil {
		return nil, nil, err
	}
	binding := telegram.StaticBinding{
		Account: tc.Account, Owner: tc.Owner, Conversation: tc.Conversation,
		Topic: tc.Topic, Persona: cfg.Persona,
	}
	adapter, err := telegram.NewAdapter(telegram.AdapterConfig{
		Persona: cfg.Persona, Account: tc.Account, PollTimeout: 2,
		AllowedDocuments: map[string]bool{"image/jpeg": true, "image/png": true},
	}, api, binding, proxy, checkpoint, mediaStore)
	if err != nil {
		return nil, nil, err
	}
	deliver := telegram.Delivery{API: api}
	result := service.FunctionalAdapter{
		Name: "telegram",
		RunFunc: func(runCtx context.Context) error {
			return adapter.Run(runCtx)
		},
		DeliverFunc: deliver.Send,
	}
	if tc.TypingEnabled {
		return result, telegram.Activity{API: api}, nil
	}
	return result, nil, nil
}

func assembleFeishu(cfg config, st *store.Store, proxy *acceptProxy, mediaStore *media.Store) (service.Adapter, activity.Feishu, error) {
	var fc feishuConfig
	if err := loadPrivateJSON(cfg.FeishuConfigFile, &fc); err != nil {
		return nil, nil, err
	}
	if fc.BotAccount == "" || fc.Owner == "" || fc.Conversation == "" ||
		!privateAbsolute(fc.AppIDFile) || !privateAbsolute(fc.AppSecretFile) {
		return nil, nil, fmt.Errorf("feishu configuration rejected")
	}
	if fc.ProcessingReactionEnabled && !safeEmojiType(fc.ProcessingEmoji) {
		return nil, nil, fmt.Errorf("feishu activity configuration rejected")
	}
	if !fc.ProcessingReactionEnabled && fc.ProcessingEmoji != "" {
		return nil, nil, fmt.Errorf("feishu activity configuration rejected")
	}
	if err := verifyRuntimeBinding(st, "feishu", fc.BotAccount, fc.Owner, fc.Conversation, fc.Topic); err != nil {
		return nil, nil, err
	}
	appID, err := securefs.LoadPrivate(fc.AppIDFile)
	if err != nil {
		return nil, nil, err
	}
	appSecret, err := securefs.LoadPrivate(fc.AppSecretFile)
	if err != nil {
		securefs.Zero(appID)
		return nil, nil, err
	}
	sdk, err := feishu.NewOfficialSDK(strings.TrimSpace(string(appID)), strings.TrimSpace(string(appSecret)), fc.BotAccount)
	securefs.Zero(appID)
	securefs.Zero(appSecret)
	if err != nil {
		return nil, nil, err
	}
	pairing := feishu.Pairing{
		PersonaID: cfg.Persona, BotAccountID: fc.BotAccount, OwnerOpenID: fc.Owner,
		ConversationID: fc.Conversation, TopicID: fc.Topic,
	}
	adapter, err := feishu.New(feishu.Config{
		Pairing: pairing, MaxImageBytes: mediaFileLimit, MaxReplyBytes: 24_000,
	}, sdk, sdk, mediaStore, proxy)
	if err != nil {
		return nil, nil, err
	}
	deliver, err := feishu.NewDelivery(sdk, fc.BotAccount, 24_000)
	if err != nil {
		return nil, nil, err
	}
	result := service.FunctionalAdapter{Name: "feishu", RunFunc: adapter.Run, DeliverFunc: deliver.Send}
	if fc.ProcessingReactionEnabled {
		return result, feishu.Activity{API: sdk, EmojiType: fc.ProcessingEmoji}, nil
	}
	return result, nil, nil
}

func safeEmojiType(value string) bool {
	if value == "" || len(value) > 64 {
		return false
	}
	for _, r := range value {
		if (r < 'A' || r > 'Z') && (r < 'a' || r > 'z') &&
			(r < '0' || r > '9') && r != '_' {
			return false
		}
	}
	return true
}

func loadPrivateJSON(path string, target any) error {
	raw, err := securefs.LoadPrivate(path)
	if err != nil {
		return err
	}
	defer securefs.Zero(raw)
	if json.Unmarshal(raw, target) != nil {
		return fmt.Errorf("private configuration rejected")
	}
	return nil
}

func privateAbsolute(path string) bool {
	return filepath.IsAbs(path) && securefs.CheckPrivateFile(path, false) == nil
}

func within(root, path string) bool {
	rel, err := filepath.Rel(root, path)
	return err == nil && rel != ".." && !strings.HasPrefix(rel, ".."+string(filepath.Separator))
}

func verifyRuntimeBinding(st *store.Store, platform, account, owner, conversation, topic string) error {
	authorized, err := st.OwnerAuthorized(platform, account, owner)
	if err != nil || !authorized {
		return fmt.Errorf("platform owner binding rejected")
	}
	if _, err := st.ResolveEndpoint(platform, account, conversation, topic); err != nil {
		return fmt.Errorf("platform endpoint binding rejected")
	}
	return nil
}
