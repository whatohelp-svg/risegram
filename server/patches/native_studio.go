package rpc

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"telesrv/internal/app/stargifts"
	"telesrv/internal/domain"
	"telesrv/internal/store/postgres"
)

// Membership and a separate per-account grant are both required. A username
// change, a reused username or a client-provided target cannot confer access.
const studioDDL = `
CREATE TABLE IF NOT EXISTS fly_studio_access(
 actor bigint PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
 drops boolean NOT NULL DEFAULT false, self_stars boolean NOT NULL DEFAULT false,
 updated_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS fly_studio_receipts(
 id bigserial PRIMARY KEY, actor bigint NOT NULL, nonce uuid NOT NULL,
 op text NOT NULL, fingerprint bytea NOT NULL, amount bigint NOT NULL,
 gift bigint, at timestamptz NOT NULL DEFAULT now(), UNIQUE(actor,nonce));
`

var studioCatalog *stargifts.Service
var studioBlobs stargifts.BlobBackend
var studioDC int

func InitFlyStudio(s *stargifts.Service, b stargifts.BlobBackend, dc int) {
	if !winterEnabled || flyAdmin.pool == nil || s == nil || b == nil {
		return
	}
	ctx, cancel := context.WithTimeout(context.Background(), 4*time.Second)
	defer cancel()
	if _, err := flyAdmin.pool.Exec(ctx, studioDDL); err != nil {
		return
	}
	studioCatalog, studioBlobs, studioDC = s, b, dc
}

type studioSpec struct {
	Nonce  string
	Title  string
	Amount int64
	Supply int
	NFT    bool
}

var studioNonce = regexp.MustCompile("^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$")

func (s studioSpec) valid(action string, size int, drops, stars bool) bool {
	if !studioNonce.MatchString(s.Nonce) || s.Amount < 1 || s.Amount > 1000000 {
		return false
	}
	switch action {
	case "studio.stars":
		return stars && size == 0 && s.Supply == 0 && !s.NFT && s.Title == ""
	case "studio.drop":
		return drops && size > 0 && size <= 512*1024 && s.Supply > 0 && s.Supply <= 1000000 && len([]rune(s.Title)) <= 60 && strings.TrimSpace(s.Title) != "" && !strings.ContainsAny(s.Title, "\n\r\x00")
	}
	return false
}
func studioAction(ctx context.Context, tx pgx.Tx, uid int64, c flyCommand, now time.Time) (flyReply, error) {
	if studioCatalog == nil || uid <= 0 || !winterEnabled || !flyRoleLocked(ctx, tx, uid) {
		return nil, flyDenied
	}
	var drops, stars bool
	if err := tx.QueryRow(ctx, "SELECT drops,self_stars FROM fly_studio_access WHERE actor=$1 FOR SHARE", uid).Scan(&drops, &stars); err != nil {
		return nil, flyDenied
	}
	if c.Action == "studio.info" {
		return flyReply{"drops": drops, "stars": stars}, nil
	}
	var spec studioSpec
	if json.Unmarshal([]byte(c.Target), &spec) != nil || !spec.valid(c.Action, len(c.Auth), drops, stars) {
		return nil, flyDenied
	}
	sum := sha256.New()
	sum.Write([]byte(c.Target))
	sum.Write(c.Auth)
	fingerprint := sum.Sum(nil)
	var id, gift int64
	err := tx.QueryRow(ctx, `INSERT INTO fly_studio_receipts(actor,nonce,op,fingerprint,amount)
 VALUES($1,$2::text::uuid,$3,$4,$5) ON CONFLICT DO NOTHING RETURNING id`, uid, spec.Nonce, c.Action, fingerprint, spec.Amount).Scan(&id)
	if errors.Is(err, pgx.ErrNoRows) {
		err = tx.QueryRow(ctx, `SELECT COALESCE(gift,0) FROM fly_studio_receipts WHERE actor=$1 AND nonce=$2::text::uuid AND op=$3 AND fingerprint=$4`, uid, spec.Nonce, c.Action, fingerprint).Scan(&gift)
	} else if err == nil && c.Action == "studio.stars" {
		err = postgres.FlyStudioCredit(ctx, tx, uid, spec.Amount, now)
	} else if err == nil {
		service := stargifts.NewService(postgres.NewStarGiftStore(tx), studioBlobs, studioDC)
		write, e := studioBundle(service, spec, c.Auth, uid, id)
		if e != nil {
			return nil, e
		}
		result, e := service.CreateCatalogBundle(ctx, write)
		if e != nil {
			return nil, e
		}
		gift = result.Catalog.Gift.ID
		_, err = tx.Exec(ctx, "UPDATE fly_studio_receipts SET gift=$1 WHERE id=$2", gift, id)
	}
	if err != nil {
		return nil, err
	}
	return flyReply{"ok": true, "gift": fmt.Sprint(gift)}, nil
}

func studioBundle(s *stargifts.Service, spec studioSpec, raw []byte, uid, id int64) (domain.StarGiftCatalogBundleWrite, error) {
	var result domain.StarGiftCatalogBundleWrite
	art, e := s.PrepareAnimation("gift.json", raw)
	if e != nil {
		return result, e
	}
	cmd := fmt.Sprintf("flystudio-%d", id)
	by := fmt.Sprintf("flygram:%d", uid)
	result.Catalog = domain.StarGiftCatalogWrite{Title: strings.TrimSpace(spec.Title), Stars: spec.Amount, Enabled: true,
		Animation: art, Limited: true, AvailabilityTotal: spec.Supply, AvailabilityRemains: spec.Supply, Actor: by, CommandID: cmd}
	if !spec.NFT {
		return result, nil
	}
	// Keep the uploaded model; a separate, monochrome vector is used for the tile pattern.
	pattern, e := s.PrepareAnimation("spark.json", []byte(`{"v":"5.7.4","w":512,"h":512,"fr":30,"ip":0,"op":60,"layers":[{"ty":4,"ind":1,"ip":0,"op":60,"st":0,"ks":{"o":{"a":0,"k":100},"r":{"a":0,"k":0},"p":{"a":0,"k":[256,256]},"a":{"a":0,"k":[0,0]},"s":{"a":0,"k":[100,100]}},"shapes":[{"ty":"rc","p":{"a":0,"k":[0,0]},"s":{"a":0,"k":[66,408]},"r":{"a":0,"k":33}},{"ty":"rc","p":{"a":0,"k":[0,0]},"s":{"a":0,"k":[408,66]},"r":{"a":0,"k":33}},{"ty":"fl","o":{"a":0,"k":100},"c":{"a":0,"k":[1,1,1,1]}}]}]}`))
	if e != nil {
		return result, e
	}
	result.Collectible = &domain.StarGiftCollectibleWrite{UpgradeStars: 1, SupplyTotal: spec.Supply, SlugPrefix: fmt.Sprintf("fgstudio%d", id), Actor: by, CommandID: cmd + "-pool",
		Models:   []domain.StarGiftCollectibleAttribute{{Kind: domain.StarGiftCollectibleModel, Name: spec.Title, Animation: &art, RarityKind: domain.StarGiftRarityPermille, RarityPermille: 1000}},
		Patterns: []domain.StarGiftCollectibleAttribute{{Kind: domain.StarGiftCollectiblePattern, Name: "Cross", Animation: &pattern, RarityKind: domain.StarGiftRarityPermille, RarityPermille: 1000}},
		Backdrops: []domain.StarGiftCollectibleAttribute{
			{Kind: domain.StarGiftCollectibleBackdrop, Name: "Black", BackdropID: 1, CenterColor: 0x3b4149, EdgeColor: 0x12161b, PatternColor: 0x05070a, TextColor: 0xffffff, RarityKind: domain.StarGiftRarityPermille, RarityPermille: 500},
			{Kind: domain.StarGiftCollectibleBackdrop, Name: "Onyx Black", BackdropID: 2, CenterColor: 0x343338, EdgeColor: 0x0c0b10, PatternColor: 0x040305, TextColor: 0xffffff, RarityKind: domain.StarGiftRarityPermille, RarityPermille: 500}}}
	return result, nil
}
