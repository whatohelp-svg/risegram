package rpc

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strconv"
	"testing"

	"github.com/iamxvbaba/td/bin"
	"github.com/iamxvbaba/td/tg"
	"go.uber.org/zap"

	"telesrv/internal/botapi"
	"telesrv/internal/domain"
)

func TestFlyGramSantaNativeWire(t *testing.T) {
	fixture := newBotAPIReceiveFixture(t, false)
	ctx, cancel := context.WithCancel(fixture.ctx)
	defer cancel()
	bots, ok := fixture.router.deps.Bots.(botapi.BotsService)
	if !ok {
		t.Fatal("native fixture must expose the registered bot")
	}
	srv, err := botapi.Start(ctx, "127.0.0.1:0", bots, nil, nil, nil, fixture.router, zap.NewNop())
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = srv.Close() })

	post := func(method string, payload any, destination any) {
		t.Helper()
		body, err := json.Marshal(payload)
		if err != nil {
			t.Fatal(err)
		}
		path := fmt.Sprintf("/bot%d:secret/%s", fixture.bot.ID, method)
		req := httptest.NewRequest(http.MethodPost, path, bytes.NewReader(body))
		req.Header.Set("Content-Type", "application/json")
		out := httptest.NewRecorder()
		srv.Handler.ServeHTTP(out, req)
		if out.Code != http.StatusOK {
			t.Fatalf("%s HTTP %d", method, out.Code)
		}
		if err := json.Unmarshal(out.Body.Bytes(), destination); err != nil {
			t.Fatalf("%s response: %v", method, err)
		}
	}
	var identity struct {
		OK bool
		Result struct {
			ID int64
			IsBot bool `json:"is_bot"`
		}
	}
	post("getMe", map[string]any{}, &identity)
	if !identity.OK || !identity.Result.IsBot || identity.Result.ID != fixture.bot.ID {
		t.Fatal("unexpected fixture Bot API identity")
	}

	// A real native supergroup command, routed through the production fanout
	// and projected by the Bot API. No service has external credentials.
	command := "/santa_draw"
	res, err := fixture.channels.SendMessage(ctx, fixture.owner.ID, domain.SendChannelMessageRequest{
		UserID: fixture.owner.ID, ChannelID: fixture.channel.ID, RandomID: 73001,
		Message: command, SkipRecipientLookup: true, Date: 100,
	})
	if err != nil {
		t.Fatal(err)
	}
	fixture.router.enqueueChannelMessageFanout(ctx, fixture.owner.ID, res, nil)
	var updates struct {
		OK bool
		Result []struct {
			UpdateID int64 `json:"update_id"`
			Message struct {
				Text string
				From struct{ ID int64 }
				Chat struct {
					ID int64
					Type string
				}
			}
		}
	}
	post("getUpdates", map[string]any{"offset": 0, "timeout": 0, "allowed_updates": []string{"message"}}, &updates)
	if !updates.OK || len(updates.Result) != 1 {
		t.Fatalf("unexpected native update count: %d", len(updates.Result))
	}
	event := updates.Result[0]
	if event.UpdateID <= 0 || event.Message.Text != command || event.Message.From.ID != fixture.owner.ID ||
		event.Message.Chat.ID != -1000000000000 - fixture.channel.ID || event.Message.Chat.Type != "supergroup" {
		t.Fatalf("invalid native command projection: %+v", event)
	}

	// Ordinary text (not rich-message blocks), safe HTML mention and protected
	// flag must persist on the recipient's history copy, not just on the wire.
	private := fmt.Sprintf("Получатель: <a href=\"tg://user?id=%d\">Test &amp; Fixture</a>", fixture.owner.ID)
	var sent struct {
		OK bool
		Result struct {
			MessageID int `json:"message_id"`
			Text string
		}
	}
	post("sendMessage", map[string]any{"chat_id": fixture.owner.ID, "text": private,
		"parse_mode": "HTML", "protect_content": true}, &sent)
	ownerHistory := privateBotAPIHistory(t, fixture, fixture.owner.ID, fixture.bot.ID)
	if !sent.OK || sent.Result.MessageID <= 0 || sent.Result.Text != "Получатель: Test & Fixture" ||
		ownerHistory.Body != sent.Result.Text || ownerHistory.RichMessage != nil || !ownerHistory.NoForwards ||
		len(ownerHistory.Entities) != 1 {
		t.Fatalf("protected native recipient history mismatch: %+v", ownerHistory)
	}
	plain, err := fixture.router.BotAPISendMessage(ctx, fixture.bot.ID, fixture.owner.ID, "ordinary reply", nil, nil, false, false, 0)
	if err != nil || plain.NoForwards {
		t.Fatalf("normal unprotected messages must still work: %+v, %v", plain, err)
	}
	exportFlyGramSantaAndroidFixture(t, fixture, identity.Result.ID, event.Message.Chat.ID, ownerHistory.NoForwards)
}

// Test-only help service restricted to a fabricated QA account. No server
// default, environment flag, login or BotFather API is changed by this test.
type flySantaFixtureHelp struct {
	HelpService
	ownerID int64
	body []byte
	ready bool
}

func (f *flySantaFixtureHelp) GetAppConfig(_ context.Context, userID int64, hash int) (domain.AppConfig, bool, error) {
	if hash != 0 {
		return domain.AppConfig{}, false, fmt.Errorf("expected the full hash-zero app-config request")
	}
	if userID != f.ownerID || !f.ready {
		return domain.AppConfig{JSON: []byte("{}")}, false, nil
	}
	return domain.AppConfig{JSON: f.body}, false, nil
}

func exportFlyGramSantaAndroidFixture(t *testing.T, fixture botAPIReceiveFixture, botAPIID, chatID int64, protected bool) {
	t.Helper()
	out := os.Getenv("FLYGRAM_SANTA_PAIR_ARTIFACT")
	if out == "" {
		return
	}
	runTemp := os.Getenv("RUNNER_TEMP")
	if runTemp == "" || !filepath.IsAbs(runTemp) || filepath.Clean(out) != filepath.Join(runTemp, "santa-native-android.properties") {
		t.Fatal("paired artifact must be written only inside runner scratch")
	}
	capability := map[string]any{"protocol": "flygram-santa-v1", "scope": "qa", "ready": true,
		"user_id": strconv.FormatInt(fixture.owner.ID, 10), "bot_id": strconv.FormatInt(botAPIID, 10),
		"bot_username": fixture.bot.Username}
	body, err := json.Marshal(map[string]any{"flygram_secret_santa_v1": capability})
	if err != nil {
		t.Fatal(err)
	}
	help := &flySantaFixtureHelp{ownerID: fixture.owner.ID, body: body, ready: true}
	fixture.router.deps.Help = help

	appConfig := func(account int64) *tg.JSONObject {
		t.Helper()
		var in bin.Buffer
		if err := (&tg.HelpGetAppConfigRequest{Hash: 0}).Encode(&in); err != nil {
			t.Fatal(err)
		}
		enc, err := fixture.router.Dispatch(WithUserID(fixture.ctx, account), [8]byte{}, 0, &in)
		if err != nil {
			t.Fatalf("native help.getAppConfig: %v", err)
		}
		cfg, ok := enc.(*tg.HelpAppConfig)
		if !ok {
			t.Fatalf("native help.getAppConfig got %T", enc)
		}
		root, ok := cfg.Config.(*tg.JSONObject)
		if !ok {
			t.Fatal("native app config was not a typed JSON object")
		}
		return root
	}
	allowed := appConfig(fixture.owner.ID)
	if len(allowed.Value) != 1 || allowed.Value[0].Key != "flygram_secret_santa_v1" {
		t.Fatal("native config response lost QA capability")
	}
	nested, ok := allowed.Value[0].Value.(*tg.JSONObject)
	if !ok || len(nested.Value) != 6 {
		t.Fatal("native config changed expected capability type")
	}
	values := make(map[string]string, len(nested.Value))
	for _, item := range nested.Value {
		switch value := item.Value.(type) {
		case *tg.JSONString:
			values[item.Key] = value.Value
		case *tg.JSONBool:
			if item.Key != "ready" || !value.Value {
				t.Fatal("unexpected native boolean payload")
			}
			values[item.Key] = strconv.FormatBool(value.Value)
		default:
			t.Fatal("unexpected native capability value type")
		}
	}
	outsideAbsent := len(appConfig(fixture.owner.ID + 70000000).Value) == 0
	help.ready = false
	revokedAbsent := len(appConfig(fixture.owner.ID).Value) == 0
	if !outsideAbsent || !revokedAbsent {
		t.Fatal("fixture disclosed capability outside the active allowlisted account")
	}
	resolved, err := fixture.router.onContactsResolveUsername(WithUserID(fixture.ctx, fixture.owner.ID),
		&tg.ContactsResolveUsernameRequest{Username: values["bot_username"]})
	if err != nil {
		t.Fatalf("native contacts.resolveUsername: %v", err)
	}
	peer, peerOK := resolved.Peer.(*tg.PeerUser)
	if !peerOK || peer.UserID != botAPIID || len(resolved.Users) != 1 {
		t.Fatal("profile did not resolve to the registered native Bot API identity")
	}
	user, userOK := resolved.Users[0].(*tg.User)
	if !userOK || user.ID != botAPIID || !user.Bot || user.Deleted || user.Min {
		t.Fatal("corresponding native user was not a verified full bot")
	}

	file, err := os.OpenFile(out, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o600)
	if err != nil {
		t.Fatal(err)
	}
	defer file.Close()
	if _, err := fmt.Fprintf(file, "fixture.source=synthetic-native-memory\napp.id=org.telegram.messenger.santaqa\nhttp.host=flygram-santa-qa.ci.invalid\ncurrent.user_id=%d\n"+
		"capability.protocol=%s\ncapability.scope=%s\ncapability.ready=%s\ncapability.user_id=%s\ncapability.bot_id=%s\ncapability.bot_username=%s\n"+
		"resolved.peer_id=%d\nresolved.user_id=%d\nresolved.bot=%t\nresolved.deleted=%t\nresolved.min=%t\n"+
		"transport.bot_id=%d\ntransport.group_id=%d\ntransport.protected=%t\ncapability.outside_absent=%t\ncapability.revoked_absent=%t\n",
		fixture.owner.ID, values["protocol"], values["scope"], values["ready"], values["user_id"], values["bot_id"], values["bot_username"],
		peer.UserID, user.ID, user.Bot, user.Deleted, user.Min, botAPIID, chatID, protected, outsideAbsent, revokedAbsent); err != nil {
		t.Fatal(err)
	}
}
