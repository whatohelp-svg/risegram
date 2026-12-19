package rpc

import (
	"context"
	"encoding/json"
	"fmt"
	"github.com/jackc/pgx/v5/pgxpool"
	"os"
	"strings"
	"telesrv/internal/domain"
	"telesrv/internal/store/postgres"
	"testing"
	"time"
)

func TestFlyUpdateNames(t *testing.T) {
	if got := flyUpdateText("RiseGram • RiseIris @RiseIrisBot https://t.me/RiseGram"); got != "FlyGram • FlyIris @RiseIrisBot https://t.me/RiseGram" {
		t.Fatal(got)
	}
}
func TestFlyActionUnavailableByDefault(t *testing.T) {
	var r Router
	for _, op := range []string{"draft", "publish", "pause", "drafts", "audit", "trades", "trade", "approve", "reject"} {
		if data, e := r.flyAction(context.Background(), `{"action":"`+op+`"}`); e == nil || data != nil {
			t.Fatal(op)
		}
	}
}

func TestFlyActionDeniesOtherUsersWithFlagsEnabled(t *testing.T) {
	old := flyAdmin
	defer func() { flyAdmin = old; flyWrites = false; flyTrades = false }()
	flyAdmin.owners = [2]int64{101, 102}
	flyWrites = true
	flyTrades = true
	r := &Router{deps: Deps{Limiter: flyAdminTestLimiter{}}}
	for _, op := range []string{"draft", "publish", "pause", "drafts", "audit", "trades", "trade", "approve", "reject"} {
		if data, e := r.flyAction(WithUserID(context.Background(), 103), `{"action":"`+op+`","uid":101}`); e == nil || data != nil {
			t.Fatal(op)
		}
	}
}

func TestFlyAdminWorkflowPostgres(t *testing.T) {
	ctx := context.Background()
	dsn := os.Getenv("TELESRV_TEST_POSTGRES_DSN")
	if dsn == "" {
		t.Skip("isolated PostgreSQL only")
	}
	cfg, e := pgxpool.ParseConfig(dsn)
	if e != nil || cfg.ConnConfig.Database != "flygram_test" {
		t.Skip("isolated PostgreSQL only")
	}
	if e = postgres.Migrate(dsn); e != nil {
		t.Fatal(e)
	}
	pool, e := postgres.Open(ctx, dsn)
	if e != nil {
		t.Fatal(e)
	}
	defer pool.Close()
	if _, e = pool.Exec(ctx, flyDDL); e != nil {
		t.Fatal(e)
	}
	stamp := time.Now().UnixNano()
	old := flyAdmin
	defer func() { flyAdmin = old; flyWrites = false }()
	flyAdmin.pool = pool
	flyWrites = true
	for i := range flyAdmin.owners {
		user, e := postgres.NewUserStore(pool).Create(ctx, domain.User{Phone: fmt.Sprintf("+197%010d%d", stamp%10000000000, i), AccessHash: stamp + int64(i), FirstName: "Test"})
		if e != nil {
			t.Fatal(e)
		}
		flyAdmin.owners[i] = user.ID
	}
	g, e := postgres.NewStarGiftStore(pool).CreateCatalogRevision(ctx, domain.StarGiftCatalogWrite{
		Title: "Test", Stars: 10, Enabled: true, Actor: "test", CommandID: fmt.Sprintf("rg-app-drop-%d-create", stamp),
		Document:  domain.Document{ID: stamp, AccessHash: stamp + 100, FileReference: []byte("test"), Date: 1700001000, MimeType: "application/x-tgsticker", Size: 4, DCID: 2, Attributes: []domain.DocumentAttribute{{Kind: domain.DocAttrSticker, Alt: "🎁"}, {Kind: domain.DocAttrFilename, FileName: "test.tgs"}}},
		Blob:      domain.FileBlob{LocationKey: fmt.Sprintf("doc:%d", stamp), Backend: domain.MediaBackendLocalFS, ObjectKey: strings.Repeat("0", 64), Size: 4, SHA256: make([]byte, 32), MimeType: "application/x-tgsticker"},
		Animation: domain.StarGiftAnimation{SourceName: "test.tgs", SourceFormat: domain.StarGiftAnimationTGS, JSON: []byte(`{"v":"5.7","layers":[{}]}`), TGS: []byte("test"), SHA256: make([]byte, 32), Width: 512, Height: 512, FrameRate: 30, OutPoint: 30}})
	if e != nil {
		t.Fatal(e)
	}
	r := &Router{deps: Deps{Limiter: flyAdminTestLimiter{}}}
	call := func(uid int64, op, target string, version int, allow bool) flyReply {
		t.Helper()
		b, _ := json.Marshal(flyCommand{Action: op, Target: target, Version: version})
		res, e := r.flyAction(WithAuthKeyID(WithUserID(ctx, uid), [8]byte{1}), string(b))
		if (e == nil) != allow {
			t.Fatalf("%s expected allowed %v got %v", op, allow, e)
		}
		if e != nil {
			return nil
		}
		var out flyReply
		if e = json.Unmarshal([]byte(res.Data), &out); e != nil {
			t.Fatal(e)
		}
		return out
	}
	a, b := flyAdmin.owners[0], flyAdmin.owners[1]
	spec := fmt.Sprintf("%d/7/45/0/0/%d-0", g.Gift.ID, g.Gift.RevisionID)
	call(a, "draft", spec+"1", 0, false)
	id := call(a, "draft", spec, 0, true)["id"].(string)
	call(a, "draft", spec, 0, true)
	call(b, "publish", id, 1, false)
	call(a, "publish", id, 1, true)
	call(a, "publish", id, 1, false)
	call(a, "pause", id, 2, true)
	call(a, "pause", id, 2, false)
	if items := call(a, "drafts", "", 0, true)["items"].([]any); len(items) != 1 {
		t.Fatal("duplicate draft")
	}
	if audit := call(b, "audit", "", 0, true)["items"].([]any); len(audit) < 3 {
		t.Fatal("missing audit")
	}
	var enabled bool
	if e = pool.QueryRow(ctx, "SELECT c.enabled FROM star_gift_catalog c JOIN fly_drafts d ON d.gift=c.gift_id WHERE d.id=$1", id).Scan(&enabled); e != nil || enabled {
		t.Fatalf("pause: %v", e)
	}
	future := fmt.Sprintf("%d/7/45/0/%d/%d-0", g.Gift.ID, time.Now().Unix()+300, g.Gift.RevisionID)
	scheduled := call(b, "draft", future, 0, true)["id"].(string)
	call(b, "publish", scheduled, 1, true)
	call(b, "pause", scheduled, 2, true)
	runDue(ctx, pool)
	if e = pool.QueryRow(ctx, "SELECT enabled FROM star_gift_catalog WHERE gift_id=$1", g.Gift.ID).Scan(&enabled); e != nil || !enabled {
		t.Fatal("source changed")
	}
}
