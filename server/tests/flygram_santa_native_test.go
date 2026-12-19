package rpc

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"testing"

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
}
