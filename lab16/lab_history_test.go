// Mounted into the pinned server's integration harness by the check profile.
package loadharness

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/iamxvbaba/td/tg"
)

func TestFlyGramLabHistory(t *testing.T) {
	ctx, cancel := context.WithTimeout(context.Background(), 90*time.Second)
	defer cancel()
	dir := t.TempDir()
	publicPath := os.Getenv("LAB_KEY")
	cfg := ProvisionConfig{
		ManifestPath: filepath.Join(dir, "manifest.json"), SessionKeyPath: filepath.Join(dir, "sessions.key"), RSAKeyPath: publicPath,
		Endpoint: Endpoint{Address: "127.0.0.1:2398", DC: 2, APIID: 1, APIHash: "hash", RSAKeyPath: publicPath, Obfuscated: true, PFS: true, TempKeyTTL: 86400},
		Accounts: 2, Concurrency: 1, PhonePrefix: DefaultPhonePrefix, Code: os.Getenv("LAB_CODE"), FirstNamePrefix: "FlyLab",
	}
	if err := GenerateSessionKey(cfg.SessionKeyPath); err != nil {
		t.Fatal(err)
	}
	manifest, err := Provision(ctx, cfg, nil)
	if err != nil {
		t.Fatal(err)
	}
	key, err := LoadSessionKey(cfg.SessionKeyPath)
	if err != nil {
		t.Fatal(err)
	}
	pub, err := loadRSAPublicKey(publicPath)
	if err != nil {
		t.Fatal(err)
	}
	id := time.Now().UnixNano()
	marker := fmt.Sprintf("FlyGram lab %d", id)
	for i, record := range manifest.Sessions {
		storage := &EncryptedFileStorage{Path: resolveSessionPath(cfg.ManifestPath, record), Key: key}
		client, err := newClient(cfg.Endpoint, pub, storage, clientHooks{})
		if err != nil {
			t.Fatal(err)
		}
		target := manifest.Sessions[1-i]
		peer := &tg.InputPeerUser{UserID: target.UserID, AccessHash: target.AccessHash}
		err = client.Run(ctx, func(ctx context.Context) error {
			raw := tg.NewClient(client)
			if i == 0 {
				_, err := raw.MessagesSendMessage(ctx, &tg.MessagesSendMessageRequest{Peer: peer, Message: marker, RandomID: id})
				return err
			}
			if _, err := raw.MessagesGetDialogs(ctx, &tg.MessagesGetDialogsRequest{OffsetPeer: &tg.InputPeerEmpty{}, Limit: 20}); err != nil {
				return err
			}
			for n := 0; n < 2; n++ {
				result, err := raw.MessagesGetHistory(ctx, &tg.MessagesGetHistoryRequest{Peer: peer, Limit: 20})
				if err != nil {
					return err
				}
				history, ok := result.AsModified()
				if !ok {
					return fmt.Errorf("history missing on read %d", n+1)
				}
				found := false
				for _, row := range history.GetMessages() {
					if m, ok := row.(*tg.Message); ok && m.Message == marker {
						found = true
					}
				}
				if !found {
					return fmt.Errorf("sent message missing on read %d", n+1)
				}
			}
			catalog, err := raw.PaymentsGetStarGifts(ctx, 0)
			if err != nil {
				return err
			}
			list, ok := catalog.AsModified()
			if !ok {
				return fmt.Errorf("gift catalog missing")
			}
			prices := map[int64]int{}
			for _, item := range list.Gifts {
				gift, ok := item.(*tg.StarGift)
				if ok && !gift.Limited && !gift.SoldOut {
					prices[gift.Stars]++
				}
			}
			for price, want := range map[int64]int{15: 2, 25: 2, 50: 4, 100: 3} {
				if prices[price] < want {
					return fmt.Errorf("expected at least %d gifts for %d stars, got %d", want, price, prices[price])
				}
			}
			t.Logf("History OK on two reads, %d gift entries", len(list.Gifts))
			return nil
		})
		if err != nil {
			t.Fatal(err)
		}
	}
}
