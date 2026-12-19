package rpc

import (
	"context"
	"encoding/json"
	"math"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/iamxvbaba/td/bin"
	"github.com/iamxvbaba/td/tg"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"telesrv/internal/domain"
)

func TestFlyAdminExactTwoOwners(t *testing.T) {
	for _, raw := range []string{"", "101", "101,101", "101,102,103", "0,101", "-1,101", "101,+102", "101,0102", "101,9223372036854775808"} {
		if got := parseFlyAdminOwners(raw); got != ([2]int64{}) {
			t.Fatalf("%q configured invalid owners", raw)
		}
	}
	owners := parseFlyAdminOwners(" 101, 102 ")
	if flyAdminSlot(owners, 101, true) != 1 || flyAdminSlot(owners, 102, true) != 2 ||
		flyAdminSlot(owners, 101, false) != 0 || flyAdminSlot(owners, 103, true) != 0 {
		t.Fatal("incorrect capability")
	}
}

func TestFlyAdminFixedRoutes(t *testing.T) {
	for _, path := range []string{"flygram.admin.v1/status/101", "flygram.admin.v1/drops/101/102", "flygram.admin.v1/drops/00", "flygram.admin.v1/drops?user_id=101", "flygram.admin.v1/grant", "flygram.admin.v1/drops/-1"} {
		if _, _, ok := flyAdminRequest(path); ok {
			t.Fatalf("%q was accepted", path)
		}
	}
	if view, before, ok := flyAdminRequest("flygram.admin.v1/drops/204"); !ok || view != "drops" || before != 204 {
		t.Fatal("valid cursor should parse")
	}
}

type flyAdminTestUsers struct {
	UsersService
	user  domain.User
	calls int
}

func (fake *flyAdminTestUsers) ByID(_ context.Context, viewer, target int64) (domain.User, bool, error) {
	fake.calls++
	return fake.user, viewer == target, nil
}

type flyAdminTestFreeze struct {
	frozen bool
}

func (f *flyAdminTestFreeze) AccountFreeze(context.Context, int64) (domain.AccountFreeze, bool, error) {
	return domain.AccountFreeze{Frozen: f.frozen}, f.frozen, nil
}

type flyAdminTestLimiter struct {
	RateLimiter
}

func (flyAdminTestLimiter) AllowN(context.Context, string, int, int, time.Duration) (bool, int, error) {
	return true, 0, nil
}

func TestFlyAdminGateFromConnectionPrincipal(t *testing.T) {
	previous := flyAdmin
	t.Cleanup(func() { flyAdmin = previous })
	flyAdmin.owners = [2]int64{101, 102}
	flyAdmin.pool = new(pgxpool.Pool) // Status path never queries PostgreSQL.
	users := &flyAdminTestUsers{user: domain.User{ID: 101}}
	freeze := &flyAdminTestFreeze{}
	router := &Router{deps: Deps{Users: users, AccountFreeze: freeze, Limiter: flyAdminTestLimiter{}}}
	path := "flygram.admin.v1/status"

	assertEmpty := func(ctx context.Context, path string) {
		t.Helper()
		got, err := router.onFlyGramNativeAdmin(ctx, path)
		if _, empty := got.(*tg.HelpDeepLinkInfoEmpty); !empty || err != nil {
			t.Fatalf("wanted denied/empty, got %T, %v", got, err)
		}
	}
	assertEmpty(context.Background(), path)
	assertEmpty(WithUserID(context.Background(), 103), path)
	assertEmpty(WithUserID(context.Background(), 101), path+"/102")
	if users.calls != 0 {
		t.Fatal("denied principal or invalid path reached the user store")
	}
	ctx := WithUserID(context.Background(), 101)
	got, err := router.onFlyGramNativeAdmin(ctx, path)
	info, ok := got.(*tg.HelpDeepLinkInfo)
	var data struct {
		Version int    `json:"version"`
		View    string `json:"view"`
		CanRead bool   `json:"can_read_drops"`
	}
	if !ok || err != nil || json.Unmarshal([]byte(info.Message), &data) != nil ||
		!data.CanRead || data.Version != 1 || data.View != "status" {
		t.Fatalf("expected scoped status response, got %T, %v", got, err)
	}
	users.user.Bot = true
	assertEmpty(ctx, path)
	users.user.Bot = false
	users.user.Deleted = true
	assertEmpty(ctx, path)
	users.user.Deleted = false
	freeze.frozen = true
	assertEmpty(ctx, path)
	freeze.frozen = false
	flyAdmin.owners = [2]int64{}
	assertEmpty(ctx, path)
}

func TestFlyAdminPreviewDocumentBoundsAndWireShape(t *testing.T) {
	doc := flyAdminDropDocument(math.MaxInt64, math.MinInt64, 2, 512<<10,
		[]byte{0xff, 0x00}, "application/x-tgsticker")
	if doc == nil {
		t.Fatal("bounded valid document was rejected")
	}
	body, err := json.Marshal(doc)
	if err != nil || string(body) != `{"id":"9223372036854775807","access_hash":"-9223372036854775808","file_reference":"/wA=","dc_id":2,"size":524288,"mime_type":"application/x-tgsticker"}` {
		t.Fatalf("wrong document wire shape: %s, %v", body, err)
	}
	cases := []struct {
		id, hash, dc, size int64
		ref                []byte
		mime               string
	}{
		{0, 1, 2, 16, []byte{1}, flyAdminPreviewMIME},
		{1, 0, 2, 16, []byte{1}, flyAdminPreviewMIME},
		{1, 1, 0, 16, []byte{1}, flyAdminPreviewMIME},
		{1, 1, 65536, 16, []byte{1}, flyAdminPreviewMIME},
		{1, 1, 2, 0, []byte{1}, flyAdminPreviewMIME},
		{1, 1, 2, (512 << 10) + 1, []byte{1}, flyAdminPreviewMIME},
		{1, 1, 2, 16, nil, flyAdminPreviewMIME},
		{1, 1, 2, 16, make([]byte, flyAdminPreviewMaxFileRef+1), flyAdminPreviewMIME},
		{1, 1, 2, 16, []byte{1}, "image/webp"},
		{1, 1, 2, 16, []byte{1}, ""},
	}
	for i, c := range cases {
		if flyAdminDropDocument(c.id, c.hash, c.dc, c.size, c.ref, c.mime) != nil {
			t.Fatalf("invalid document survived case %d", i)
		}
	}
	bounded := flyAdminDropDocument(1, -1, 2, 16, make([]byte, flyAdminPreviewMaxFileRef), flyAdminPreviewMIME)
	if bounded == nil {
		t.Fatal("maximum bounded reference dropped")
	}
	list := flyAdminDropList{Version: 1, View: "drops", Items: make([]flyAdminDrop, flyAdminPageSize)}
	for i := range list.Items {
		list.Items[i].PreviewDocument = bounded
		list.Items[i].Title = strings.Repeat("&", 160)
	}
	body, err = json.Marshal(list)
	if err != nil || len(body) > 48<<10 {
		t.Fatalf("ordinary full page exceeded its wire bound: %d, %v", len(body), err)
	}
}

func TestFlyAdminDropDocumentsDenyBeforeCatalogQuery(t *testing.T) {
	previous := flyAdmin
	t.Cleanup(func() { flyAdmin = previous })
	flyAdmin.owners = [2]int64{101, 102}
	flyAdmin.pool = new(pgxpool.Pool) // A denied caller must not reach this pool.
	users := &flyAdminTestUsers{user: domain.User{ID: 101}}
	freeze := &flyAdminTestFreeze{}
	router := &Router{deps: Deps{Users: users, AccountFreeze: freeze, Limiter: flyAdminTestLimiter{}}}
	path := flyAdminPrefix + "drops"
	denied := func(ctx context.Context, raw string) {
		t.Helper()
		value, err := router.onFlyGramNativeAdmin(ctx, raw)
		if _, ok := value.(*tg.HelpDeepLinkInfoEmpty); !ok || err != nil {
			t.Fatalf("expected empty response, got %T, %v", value, err)
		}
	}
	denied(context.Background(), path)
	denied(WithUserID(context.Background(), 103), path)
	denied(WithUserID(context.Background(), 101), path+"/ignored")
	if users.calls != 0 {
		t.Fatal("invalid/auth-denied requests reached user lookup")
	}
	owner := WithUserID(context.Background(), 101)
	users.user.ID = 102
	denied(owner, path)
	users.user.ID = 101
	users.user.Bot = true
	denied(owner, path)
	users.user.Bot = false
	users.user.Deleted = true
	denied(owner, path)
	users.user.Deleted = false
	freeze.frozen = true
	denied(owner, path)
	freeze.frozen = false
	router.deps.Limiter = nil
	denied(owner, path)
}

func TestFlyAdminDropDocumentsPostgresFixture(t *testing.T) {
	dsn := os.Getenv("FLYGRAM_ADMIN_DROP_FIXTURE_DSN")
	if dsn == "" {
		t.Skip("requires an isolated local synthetic PostgreSQL fixture")
	}
	cfg, err := pgxpool.ParseConfig(dsn)
	if err != nil || cfg.ConnConfig.Host != "127.0.0.1" || !strings.HasSuffix(cfg.ConnConfig.Database, "_test") {
		t.Fatal("fixture requires a loopback _test database")
	}
	cfg.MaxConns = 1 // Keep temporary tables on the same test connection.
	cfg.ConnConfig.DefaultQueryExecMode = pgx.QueryExecModeExec
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	pool, err := pgxpool.NewWithConfig(ctx, cfg)
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()
	if _, err := pool.Exec(ctx, `
CREATE TEMP TABLE star_gift_catalog (
    gift_id bigint PRIMARY KEY, active_revision_id bigint, availability_remains integer, enabled boolean,
    collectible_revision_id bigint
);
CREATE TEMP TABLE star_gift_collectible_revisions (
    id bigint PRIMARY KEY, status text, upgrade_stars integer, supply_total integer, issued integer
);
CREATE TEMP TABLE users (id bigint PRIMARY KEY, is_bot boolean, deleted_at timestamptz);
INSERT INTO users VALUES (101,false,NULL),(102,false,NULL),(103,true,NULL),(104,false,now()),(777000,false,NULL);
CREATE TEMP TABLE star_gift_catalog_revisions (
    id bigint PRIMARY KEY, gift_id bigint, title text, stars bigint, availability_total integer,
    sold_out boolean, document_id bigint, animation_sha256 bytea, command_id text, limited boolean DEFAULT true
);
CREATE TEMP TABLE documents (
    id bigint PRIMARY KEY, access_hash bigint, file_reference bytea, dc_id integer, size bigint, mime_type text
);
CREATE TEMP TABLE file_blobs (
    location_key text PRIMARY KEY, backend text, object_key text, size bigint, sha256 bytea, mime_type text
);
INSERT INTO documents
SELECT 900+i,
       CASE WHEN i=1 THEN -9223372036854775808::numeric ELSE 12345 END::bigint,
       CASE i WHEN 5 THEN decode(repeat('ab',513),'hex') WHEN 9 THEN decode('','hex') ELSE decode('ff00','hex') END,
       CASE WHEN i=7 THEN 0 ELSE 2 END,
       CASE WHEN i=8 THEN 524289 ELSE 256 END,
       CASE WHEN i=6 THEN 'image/webp' ELSE 'application/x-tgsticker' END
FROM generate_series(1,14) i;
INSERT INTO documents VALUES (99,23456,decode('0011','hex'),2,256,'application/x-tgsticker');
INSERT INTO star_gift_catalog(gift_id,active_revision_id,availability_remains,enabled)
SELECT 100+i,i,CASE WHEN i=2 THEN 0 ELSE 3 END,i<>1 FROM generate_series(1,14) i;
INSERT INTO star_gift_catalog_revisions
    (id,gift_id,title,stars,availability_total,sold_out,document_id,animation_sha256,command_id)
SELECT i,
       CASE WHEN i=12 THEN 9999 ELSE 100+i END,
       'fixture title',10,5,i=2,
       CASE WHEN i=11 THEN 99999 ELSE 900+i END,
       decode(repeat('11',32),'hex'),
       CASE WHEN i IN (10,12) THEN 'unrelated' ELSE 'rg-app-drop-'||i||'-create' END
FROM generate_series(1,14) i;
-- A wrong source relation must not leak metadata even if the requested gift
-- does have its own registered historical import revision.
INSERT INTO star_gift_catalog_revisions VALUES (50,112,'prior source',10,5,false,99,decode(repeat('11',32),'hex'),'rg-app-drop-112-create',true);
INSERT INTO file_blobs
SELECT 'doc:'||id,'localfs','synthetic-only:'||id,
       CASE WHEN id=904 THEN size+1 ELSE size END,
       decode(repeat(CASE WHEN id=903 THEN '22' ELSE '11' END,32),'hex'),
       mime_type
FROM documents WHERE id<>910 AND id<>911 AND id<>914;
`, pgx.QueryExecModeSimpleProtocol); err != nil {
		t.Fatal(err)
	}

	previous := flyAdmin
	t.Cleanup(func() { flyAdmin = previous })
	flyAdmin.owners, flyAdmin.pool = [2]int64{101, 102}, pool
	r := &Router{deps: Deps{
		Users:         &flyAdminTestUsers{user: domain.User{ID: 101}},
		AccountFreeze: &flyAdminTestFreeze{},
		Limiter:       flyAdminTestLimiter{},
	}}
	value, err := r.onFlyGramNativeAdmin(WithUserID(ctx, 101), flyAdminPrefix+"drops")
	info, ok := value.(*tg.HelpDeepLinkInfo)
	if err != nil || !ok {
		t.Fatalf("authorized list did not return info: %T, %v", value, err)
	}

	// Encode and decode the actual MTProto response type before decoding JSON.
	var wire bin.Buffer
	if err := info.Encode(&wire); err != nil {
		t.Fatal(err)
	}
	var decoded tg.HelpDeepLinkInfo
	if err := decoded.Decode(&wire); err != nil {
		t.Fatal(err)
	}
	var list flyAdminDropList
	if err := json.Unmarshal([]byte(decoded.Message), &list); err != nil {
		t.Fatal(err)
	}
	// Old clients understand only the unversioned preview ID in each row.
	var legacy struct {
		Version int    `json:"version"`
		View    string `json:"view"`
		Items   []struct {
			GiftID      string `json:"gift_id"`
			PreviewGift string `json:"preview_gift_id"`
		} `json:"items"`
	}
	if err := json.Unmarshal([]byte(decoded.Message), &legacy); err != nil || legacy.Version != 1 || legacy.View != "drops" || len(legacy.Items) != len(list.Items) {
		t.Fatalf("legacy published drop list could not decode: %v", err)
	}
	for _, item := range legacy.Items {
		if (item.GiftID == "101" || item.GiftID == "102") && item.PreviewGift != "" {
			t.Fatal("legacy parser saw public art advertised for a paused/sold-out gift")
		}
	}

	byID := make(map[string]flyAdminDrop)
	for _, gift := range list.Items {
		byID[gift.GiftID] = gift
	}
	if len(byID) != 13 || list.View != "drops" || list.Version != 1 {
		t.Fatalf("unexpected publication list: count=%d", len(byID))
	}
	paused := byID["101"]
	if paused.Enabled || paused.PreviewGift != "" || paused.PreviewDocument == nil ||
		paused.PreviewDocument.ID != "901" || paused.PreviewDocument.AccessHash != "-9223372036854775808" ||
		paused.PreviewDocument.Size != 256 || len(paused.PreviewDocument.FileReference) != 2 {
		t.Fatal("paused native drop did not get its exact owner preview")
	}
	if soldOut := byID["102"]; !soldOut.Enabled || soldOut.PreviewGift != "" ||
		soldOut.PreviewDocument == nil || soldOut.PreviewDocument.ID != "902" {
		t.Fatal("sold-out drop did not get its exact owner preview")
	}
	for _, id := range []string{"103", "104", "105", "106", "107", "108", "109", "111", "112", "114"} {
		if byID[id].PreviewDocument != nil {
			t.Fatalf("invalid/absent/foreign artwork returned for synthetic gift %s", id)
		}
	}
	if active := byID["113"]; active.PreviewGift != "113" || active.PreviewDocument == nil || active.PreviewDocument.ID != "913" {
		t.Fatal("active drop did not keep both preview paths")
	}
	if byID["103"].PreviewGift != "103" || byID["114"].PreviewGift != "114" || byID["111"].PreviewGift != "" {
		t.Fatal("legacy public preview behavior changed")
	}

	ctxOwner := WithUserID(ctx, 101)
	status, err := r.onFlyGramNativeAdmin(ctxOwner, flyAdminPrefix+"status")
	statusInfo, ok := status.(*tg.HelpDeepLinkInfo)
	if err != nil || !ok || !strings.Contains(statusInfo.Message, "\"can_read_overview\":true") ||
		!strings.Contains(statusInfo.Message, "\"can_read_drops\":true") ||
		!strings.Contains(statusInfo.Message, "\"can_preview_drops\":true") {
		t.Fatalf("status response lost legacy capabilities or overview: %T, %v", status, err)
	}
	overview, err := r.onFlyGramNativeAdmin(ctxOwner, flyAdminPrefix+"overview")
	overviewInfo, ok := overview.(*tg.HelpDeepLinkInfo)
	if err != nil || !ok {
		t.Fatalf("overview response failed: %T, %v", overview, err)
	}
	var stats flyAdminOverview
	if err := json.Unmarshal([]byte(overviewInfo.Message), &stats); err != nil ||
		stats != (flyAdminOverview{Version: 1, View: "overview", UsersTotal: 2, PublishedDrops: 13, ActiveDrops: 10}) {
		t.Fatalf("unexpected overview: %+v, %v", stats, err)
	}
	draft, err := r.onFlyGramNativeAdmin(ctxOwner, flyAdminPrefix+"drop-preview/113/5/10/0/0/0")
	draftInfo, ok := draft.(*tg.HelpDeepLinkInfo)
	if err != nil || !ok {
		t.Fatalf("legacy draft preview not available for active publication: %T, %v", draft, err)
	}
	var oldDraft flyAdminDropPreview
	if err := json.Unmarshal([]byte(draftInfo.Message), &oldDraft); err != nil ||
		oldDraft.Version != 1 || oldDraft.View != "drop_preview" || oldDraft.PreviewGift != "113" ||
		oldDraft.Price != 10 || oldDraft.Supply != 5 || strings.Contains(draftInfo.Message, "preview_document") {
		t.Fatalf("unexpected legacy draft response: %+v, %v", oldDraft, err)
	}
	if pausedDraft, err := r.onFlyGramNativeAdmin(ctxOwner, flyAdminPrefix+"drop-preview/101/5/10/0/0/0"); pausedDraft != nil || err == nil {
		t.Fatalf("paused publication unexpectedly enabled a draft preview: %T, %v", pausedDraft, err)
	}
	for _, forbidden := range []string{"synthetic-only:", "object_key", "backend", "animation_sha256"} {
		if strings.Contains(info.Message, forbidden) {
			t.Fatalf("unexpected internal metadata field %q", forbidden)
		}
	}
}

func TestFlyAdminOverviewFixedRouteAndCounts(t *testing.T) {
	view, before, ok := flyAdminRequest("flygram.admin.v1/overview")
	if !ok || view != "overview" || before != 0 {
		t.Fatal("missing overview route")
	}
	for _, path := range []string{"flygram.admin.v1/overview/1", "flygram.admin.v1/overview/", "flygram.admin.v1/overview?owner=101"} {
		if _, _, ok := flyAdminRequest(path); ok {
			t.Fatalf("unexpected overview suffix accepted: %q", path)
		}
	}
	for _, tc := range []struct {
		value flyAdminOverview
		valid bool
	}{
		{flyAdminOverview{}, true},
		{flyAdminOverview{UsersTotal: flyAdminOverviewMax, PublishedDrops: flyAdminOverviewMax, ActiveDrops: flyAdminOverviewMax}, true},
		{flyAdminOverview{UsersTotal: flyAdminOverviewMax + 1}, false},
		{flyAdminOverview{PublishedDrops: flyAdminOverviewMax + 1}, false},
		{flyAdminOverview{UsersTotal: -1}, false},
		{flyAdminOverview{PublishedDrops: -1}, false},
		{flyAdminOverview{ActiveDrops: -1}, false},
		{flyAdminOverview{PublishedDrops: 2, ActiveDrops: 3}, false},
	} {
		if got := tc.value.valid(); got != tc.valid {
			t.Fatalf("valid(%+v) = %v want %v", tc.value, got, tc.valid)
		}
	}
}

func TestFlyAdminOverviewFailClosedBeforeQuery(t *testing.T) {
	previous := flyAdmin
	t.Cleanup(func() { flyAdmin = previous })
	flyAdmin.owners = [2]int64{101, 102}
	flyAdmin.pool = new(pgxpool.Pool) // Would panic if a denied request reached PostgreSQL.
	users := &flyAdminTestUsers{user: domain.User{ID: 101}}
	freeze := &flyAdminTestFreeze{}
	router := &Router{deps: Deps{Users: users, AccountFreeze: freeze, Limiter: flyAdminTestLimiter{}}}
	path := "flygram.admin.v1/overview"
	denied := func(ctx context.Context, path string) {
		t.Helper()
		got, err := router.onFlyGramNativeAdmin(ctx, path)
		if _, empty := got.(*tg.HelpDeepLinkInfoEmpty); !empty || err != nil {
			t.Fatalf("wanted empty denial, got %T, %v", got, err)
		}
	}
	denied(context.Background(), path)
	denied(WithUserID(context.Background(), 103), path)
	denied(WithUserID(context.Background(), 101), path+"/102")
	if users.calls != 0 {
		t.Fatal("unauthorized or malformed request reached account store")
	}
	ctx := WithUserID(context.Background(), 101)
	users.user.ID = 102
	denied(ctx, path)
	users.user.ID = 101
	users.user.Bot = true
	denied(ctx, path)
	users.user.Bot = false
	users.user.Deleted = true
	denied(ctx, path)
	users.user.Deleted = false
	freeze.frozen = true
	denied(ctx, path)
	freeze.frozen = false
	router.deps.Limiter = nil
	denied(ctx, path)
	router.deps.Limiter = flyAdminTestLimiter{}
	flyAdmin.owners = [2]int64{}
	denied(ctx, path)
}
