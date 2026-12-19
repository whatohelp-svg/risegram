package rpc

import (
    "bufio"
    "context"
    "encoding/json"
    "fmt"
    "os"
    "os/exec"
    "path/filepath"
    "strconv"
    "strings"
    "sync"
    "testing"
    "time"

    "github.com/iamxvbaba/td/bin"
    "github.com/iamxvbaba/td/tg"
)

// Unlike the broad upstream capture fixture, this fixture separates
// concurrent authorizations using the physical origin and session tuple.
type flyDropScopedSessionKey struct {
    origin [8]byte
    id int64
}

type flyDropScopedSessions struct {
    *captureSessions
    mu sync.Mutex
    auth map[flyDropScopedSessionKey][8]byte
    users map[flyDropScopedSessionKey]int64
}

func (s *flyDropScopedSessions) BindAuthKeyForSession(origin [8]byte, id int64, effective [8]byte) {
    s.mu.Lock()
    defer s.mu.Unlock()
    s.auth[flyDropScopedSessionKey{origin, id}] = effective
}
func (s *flyDropScopedSessions) AuthKeyIDForSession(origin [8]byte, id int64) ([8]byte, bool) {
    s.mu.Lock()
    defer s.mu.Unlock()
    v, ok := s.auth[flyDropScopedSessionKey{origin, id}]
    return v, ok
}
func (s *flyDropScopedSessions) BindUserForAuthKey(origin [8]byte, id int64, actor int64) {
    s.mu.Lock()
    defer s.mu.Unlock()
    s.users[flyDropScopedSessionKey{origin, id}] = actor
}
func (s *flyDropScopedSessions) UserIDResolvedForAuthKey(origin [8]byte, id int64) (int64, bool) {
    s.mu.Lock()
    defer s.mu.Unlock()
    v, ok := s.users[flyDropScopedSessionKey{origin, id}]
    return v, ok
}

func TestFlyGramTypedDropVisibilityPair(t *testing.T) {
    f := newBotAPIReceiveFixture(t, false)
    repo := os.Getenv("FLYGRAM_DROP_FIXTURE_REPO")
    scratch := os.Getenv("RUNNER_TEMP")
    if !filepath.IsAbs(repo) || !filepath.IsAbs(scratch) {
        t.Fatal("the isolated workflow must supply fixture checkout and scratch")
    }
    ctx, stop := context.WithTimeout(context.Background(), 25*time.Second)
    defer stop()
    other := f.owner.ID + 70000
    proc := exec.CommandContext(ctx, "python3", "-I", filepath.Join(repo, "server", "tests", "drop_visibility_pair_runner.py"),
        strconv.FormatInt(f.owner.ID, 10), strconv.FormatInt(other, 10))
    // Allow only tooling, isolated path, and locale into the fixture process.
    proc.Env = []string{"PATH=" + os.Getenv("PATH"), "LANG=C.UTF-8", "TMPDIR=" + t.TempDir()}
    in, err := proc.StdinPipe()
    if err != nil { t.Fatal(err) }
    out, err := proc.StdoutPipe()
    if err != nil { t.Fatal(err) }
    proc.Stderr = os.Stderr
    if err := proc.Start(); err != nil { t.Fatal(err) }
    defer func() {
        _ = in.Close()
        if err := proc.Wait(); err != nil { t.Errorf("isolated Python fixture: %v", err) }
    }()
    lines := bufio.NewScanner(out)
    exchanges := 0
    pipe := func(call flyDropFixtureCall) (json.RawMessage, error) {
        wire, err := json.Marshal(call)
        if err != nil { return nil, err }
        exchanges++
        if _, err := fmt.Fprintln(in, string(wire)); err != nil { return nil, err }
        if !lines.Scan() {
            return nil, fmt.Errorf("fixture reply unavailable: %v", lines.Err())
        }
        return append(json.RawMessage(nil), lines.Bytes()...), nil
    }
    frozen := &flyDropFixtureFreeze{}
    f.router.deps.AccountFreeze = frozen
    authA, authB := [8]byte{17}, [8]byte{19} // synthetic only
    baseSessions, ok := f.router.deps.Sessions.(*captureSessions)
    if !ok {
        t.Fatal("unexpected native session fixture")
    }
    sessions := &flyDropScopedSessions{captureSessions: baseSessions,
        auth: make(map[flyDropScopedSessionKey][8]byte), users: make(map[flyDropScopedSessionKey]int64)}
    // Exercise the no-origin denial even when a fixture has remembered a
    // canonical authorization for the supplied numeric session.
    sessions.BindAuthKeyForSession([8]byte{}, 777, authA)
    f.router.deps.Sessions = sessions
    flyDropVisibilityFixture = &flyDropFixtureTransport{owners: [2]int64{f.owner.ID, other}, botID: f.bot.ID, call: pipe,
        sessionReference: func(actor int64, origin [8]byte, authorization [8]byte, id int64) string {
            if actor != f.owner.ID || origin != authorization {
                return ""
            }
            switch {
            case authorization == authA && id == 777:
                return "mtproto_fixture_0000000000000309"
            case authorization == authA && id == 778:
                return "mtproto_fixture_000000000000030a"
            case authorization == authB && id == 777:
                return "mtproto_fixture_000000000000030b"
            default:
                return ""
            }
        },
    }
    defer func() { flyDropVisibilityFixture = nil }()

    owner := WithSessionID(WithAuthKeyID(WithUserID(ctx, f.owner.ID), authA), 777)
    alternateSession := WithSessionID(WithAuthKeyID(WithUserID(ctx, f.owner.ID), authA), 778)
    sameNumberOtherAuth := WithSessionID(WithAuthKeyID(WithUserID(ctx, f.owner.ID), authB), 777)
    outsider := WithSessionID(WithAuthKeyID(WithUserID(ctx, f.owner.ID+99999), authA), 777)
    bot := &tg.InputUser{UserID: f.bot.ID, AccessHash: f.bot.AccessHash}
    dispatch := func(c context.Context, inputBot tg.InputUserClass, method, body string) (map[string]json.RawMessage, bool) {
        t.Helper()
        req := &tg.BotsInvokeWebViewCustomMethodRequest{Bot: inputBot, CustomMethod: method, Params: tg.DataJSON{Data: body}}
        var request bin.Buffer
        if err := req.Encode(&request); err != nil { t.Fatal(err) }
        // This is the synthetic transport envelope; Dispatch deliberately
        // replaces context metadata from these authoritative arguments.
        authorizationID, _ := AuthKeyIDFrom(c)
        sessionID, _ := SessionIDFrom(c)
        enc, err := f.router.Dispatch(c, authorizationID, sessionID, &request)
        if err != nil { return nil, false }
        response, ok := enc.(*tg.DataJSON)
        if !ok { return nil, false }
        var reply map[string]json.RawMessage
        if err := json.Unmarshal([]byte(response.Data), &reply); err != nil { t.Fatal(err) }
        return reply, string(reply["ok"]) == "true"
    }
    peek := func() map[string]json.RawMessage {
        t.Helper()
        msg, err := pipe(flyDropFixtureCall{Operation: "fixture.inspect"})
        if err != nil { t.Fatal(err) }
        var state map[string]json.RawMessage
        if err := json.Unmarshal(msg, &state); err != nil { t.Fatal(err) }
        return state
    }
    prepare := func(body string) string {
        t.Helper()
        reply, ok := dispatch(owner, bot, flyDropVisibilityPrepare, body)
        if !ok { t.Fatal("qualified native stage preview failed") }
        var plan struct{ ConfirmationID string `json:"confirmation_id"` }
        if err := json.Unmarshal(reply["result"], &plan); err != nil || plan.ConfirmationID == "" {
            t.Fatal("no typed confirmation")
        }
        return fmt.Sprintf("{\"confirmation_id\":%q}", plan.ConfirmationID)
    }
    negative := func(c context.Context, inputBot tg.InputUserClass, method, body string) {
        t.Helper()
        if _, ok := dispatch(c, inputBot, method, body); ok { t.Fatal("restricted native operation succeeded") }
    }

    good := "{\"drop_id\":\"6\",\"enabled\":false}"
    negative(outsider, bot, flyDropVisibilityPrepare, good)
    negative(WithAuthKeyID(WithUserID(ctx, f.owner.ID), authA), bot, flyDropVisibilityPrepare, good)
    negative(WithSessionID(WithUserID(ctx, f.owner.ID), 777), bot, flyDropVisibilityPrepare, good)
    negative(owner, &tg.InputUserSelf{}, flyDropVisibilityPrepare, good)
    negative(owner, bot, flyDropVisibilityPrefix+"fixture.web-toggle-twice", "{}")
    negative(owner, bot, flyDropVisibilityPrepare, "{\"drop_id\":\"6\",\"enabled\":false,\"actor\":42}")
    negative(owner, bot, flyDropVisibilityPrepare, "{\"drop_id\":\"6\",\"enabled\":false,\"enabled\":true}")
    negative(owner, bot, flyDropVisibilityPrepare, "{\"drop_id\":\"6\",\"enabled\":\"false\"}")
    frozen.frozen = f.owner.ID
    negative(owner, bot, flyDropVisibilityPrepare, good)
    frozen.frozen = 0
    if exchanges != 0 { t.Fatal("denied gate passed data to the private fixture") }

    status := func(c context.Context) *tg.HelpDeepLinkInfo {
        t.Helper()
        req := &tg.HelpGetDeepLinkInfoRequest{Path:"flygram.admin.v1/status"}
        var request bin.Buffer
        if err := req.Encode(&request); err != nil { t.Fatal(err) }
        authorizationID, _ := AuthKeyIDFrom(c)
        sessionID, _ := SessionIDFrom(c)
        enc, err := f.router.Dispatch(c, authorizationID, sessionID, &request)
        if err != nil { t.Fatal(err) }
        info, _ := enc.(*tg.HelpDeepLinkInfo)
        return info
    }
    if status(outsider) != nil || status(WithUserID(ctx, f.owner.ID)) != nil {
        t.Fatal("capability leaked to outsider or missing session")
    }
    info := status(owner)
    if info == nil || !strings.Contains(info.Message, "\"can_read_authoritative_drops\":true") ||
        !strings.Contains(info.Message, "\"can_change_drop_visibility\":true") ||
        !strings.Contains(info.Message, fmt.Sprintf("\"drop_admin_bot_id\":\"%d\"", f.bot.ID)) {
        t.Fatal("live fixture status did not return exact QA scoped bot identity")
    }

    negative(outsider, bot, flyDropVisibilityList, "{}")
    negative(owner, bot, flyDropVisibilityList, "{\"before_id\":\"06\"}")
    negative(owner, bot, flyDropVisibilityList, "{\"owner\":201}")
    draftList, ok := dispatch(owner, bot, flyDropVisibilityList, "{}")
    if !ok || !strings.Contains(string(draftList["result"]), "\"drop_id\":\"12\"") ||
        !strings.Contains(string(draftList["result"]), "\"drop_id\":\"6\"") {
        t.Fatal("authoritative SQLite draft list did not contain paused and active drafts")
    }
    cursorList, ok := dispatch(owner, bot, flyDropVisibilityList, "{\"before_id\":\"12\"}")
    if !ok || strings.Contains(string(cursorList["result"]), "\"drop_id\":\"12\"") ||
        !strings.Contains(string(cursorList["result"]), "\"drop_id\":\"6\"") {
        t.Fatal("authoritative cursor was not descending and exclusive")
    }

    negative(outsider, bot, flyDropVisibilityDetails, "{\"drop_id\":\"6\"}")
    negative(owner, bot, flyDropVisibilityDetails, "{\"drop_id\":\"9000000000000114\"}")
    detail, ok := dispatch(owner, bot, flyDropVisibilityDetails, "{\"drop_id\":\"6\"}")
    if !ok || !strings.Contains(string(detail["result"]), "\"drop_id\":\"6\"") ||
        !strings.Contains(string(detail["result"]), "\"sold\":1") ||
        !strings.Contains(string(detail["result"]), "\"can_upgrade\":false") {
        t.Fatal("exact draft details did not match the authoritative SQLite draft")
    }
    pauseToken := prepare(good)
    initial := peek()
    if string(initial["audit"]) != "0" || string(initial["state"]) != "[[6,1,0],[12,0,0]]" {
        t.Fatal("preview mutated the authoritative SQLite fixture")
    }
    negative(alternateSession, bot, flyDropVisibilityConfirm, pauseToken)
    if _, ok := dispatch(sameNumberOtherAuth, bot, flyDropVisibilityPrepare, good); !ok {
        t.Fatal("the distinct synthetic authorization should have its own permitted preview")
    }
    negative(sameNumberOtherAuth, bot, flyDropVisibilityConfirm, pauseToken)
    negative(owner, bot, flyDropVisibilityConfirm, "{\"confirmation_id\":\"not-issued\"}")
    negative(owner, bot, flyDropVisibilityConfirm, pauseToken[:len(pauseToken)-1]+",\"enabled\":true}")
    pause, ok := dispatch(owner, bot, flyDropVisibilityConfirm, pauseToken)
    if !ok { t.Fatal("confirmed synthetic pause failed") }
    replay, ok := dispatch(owner, bot, flyDropVisibilityConfirm, pauseToken)
    if !ok || string(replay["result"]) != string(pause["result"]) { t.Fatal("same-session receipt was not idempotent") }

    stale := prepare("{\"drop_id\":\"12\",\"enabled\":true}")
    raw, err := pipe(flyDropFixtureCall{Operation: "fixture.web-toggle-twice"})
    if err != nil || string(raw) != "{\"ok\":true}" { t.Fatalf("fixture web toggle control: %v", err) }
    negative(owner, bot, flyDropVisibilityConfirm, stale)
    resume := prepare("{\"drop_id\":\"12\",\"enabled\":true}")
    if _, ok := dispatch(owner, bot, flyDropVisibilityConfirm, resume); !ok { t.Fatal("confirmed synthetic resume failed") }
    after := peek()
    if string(after["state"]) != "[[6,0,1],[12,1,3]]" || string(after["audit"]) != "2" ||
        string(initial["holds"]) != string(after["holds"]) || string(initial["balances"]) != string(after["balances"]) {
        t.Fatal("unexpected audit, revision, unrelated data or exact draft state")
    }

    if info := status(owner); info == nil ||
        !strings.Contains(info.Message, "\"can_read_support_summary\":true") ||
        !strings.Contains(info.Message, "\"can_read_moderation_summary\":false") {
        t.Fatal("summary capabilities were not independently granted")
    }
    negative(outsider, bot, flyAdminSupportSummary, "{}")
    negative(WithUserID(ctx, f.owner.ID), bot, flyAdminSupportSummary, "{}")
    negative(owner, &tg.InputUserSelf{}, flyAdminSupportSummary, "{}")
    negative(owner, bot, flyAdminSupportSummary, "{\"ticket_id\":1}")
    beforeUnknown := exchanges
    negative(owner, bot, "flygram.admin.support.v1.details", "{}")
    negative(owner, bot, "flygram.admin.moderation.v2.resolve", "{}")
    if exchanges != beforeUnknown { t.Fatal("unknown reserved methods reached sealed bridge") }
    negative(owner, bot, flyAdminModerationSummary, "{}")
    negative(owner, bot, flyAdminSupportOpen, "{}")
    negative(owner, bot, flyAdminSupportDetail, "{\"ticket_id\":\"1\"}")
    help, ok := dispatch(owner, bot, flyAdminSupportSummary, "{}")
    if !ok || string(help["result"]) != "{\"version\":1,\"view\":\"support_summary\",\"open\":2,\"priority_open\":1,\"answered\":1,\"closed\":1}" {
        t.Fatal("native support aggregate leaked fields or did not match exact authoritative counts")
    }
    if raw, err := pipe(flyDropFixtureCall{Operation:"fixture.swap-queue-grant"}); err != nil || string(raw) != "{\"ok\":true}" {
        t.Fatal("failed to swap isolated view grants")
    }
    if info := status(owner); info == nil ||
        !strings.Contains(info.Message, "\"can_read_support_summary\":false") ||
        !strings.Contains(info.Message, "\"can_read_moderation_summary\":true") {
        t.Fatal("support and moderation grants were not independent")
    }
    negative(owner, bot, flyAdminSupportSummary, "{}")
    negative(owner, bot, flyAdminModerationSummary, "{\"target\":\"ignored\"}")
    mod, ok := dispatch(owner, bot, flyAdminModerationSummary, "{}")
    if !ok || string(mod["result"]) != "{\"version\":1,\"view\":\"moderation_summary\",\"pending_total\":3,\"pending_scam\":1,\"pending_fake\":1}" {
        t.Fatal("native moderation aggregate leaked fields or did not match exact authoritative counts")
    }
    if info := status(owner); info == nil ||
        !strings.Contains(info.Message, "\"can_read_support_ticket_metadata\":true") ||
        !strings.Contains(info.Message, "\"can_read_support_summary\":false") {
        t.Fatal("ticket metadata scope was not independent from support summary")
    }
    fixtureStep := func(op string) {
        t.Helper()
        if raw, err := pipe(flyDropFixtureCall{Operation: op}); err != nil || string(raw) != "{\"ok\":true}" {
            t.Fatalf("fixture control %s failed: %v", op, err)
        }
    }
    fixtureStep("fixture.support-page")
    negative(outsider, bot, flyAdminSupportOpen, "{}")
    negative(owner, &tg.InputUserSelf{}, flyAdminSupportDetail, "{\"ticket_id\":\"1\"}")
    negative(owner, bot, flyAdminSupportOpen, "{\"before_id\":15}")
    negative(owner, bot, flyAdminSupportDetail, "{\"ticket_id\":\"01\"}")
    negative(owner, bot, flyAdminSupportDetail, "{\"ticket_id\":\"3\"}")  // already answered
    negative(owner, bot, flyAdminSupportDetail, "{\"ticket_id\":\"9999\"}")
    page, ok := dispatch(owner, bot, flyAdminSupportOpen, "{}")
    var openPage struct {
        Items []struct { TicketID string `json:"ticket_id"` } `json:"items"`
        Cursor string `json:"next_cursor"`
    }
    if !ok || json.Unmarshal(page["result"], &openPage) != nil || len(openPage.Items) != 20 ||
        openPage.Items[0].TicketID != "34" || openPage.Items[19].TicketID != "15" || openPage.Cursor != "15" ||
        strings.Contains(string(page["result"]), "PRIVATE") {
        t.Fatal("first ticket metadata page wrong or exposed private fields")
    }
    page, ok = dispatch(owner, bot, flyAdminSupportOpen, "{\"before_id\":\"15\"}")
    if !ok || !strings.Contains(string(page["result"]), "\"ticket_id\":\"14\"") ||
        strings.Contains(string(page["result"]), "\"ticket_id\":\"15\"") ||
        !strings.Contains(string(page["result"]), "\"next_cursor\":null") {
        t.Fatal("second ticket page incorrect")
    }
    ticket, ok := dispatch(owner, bot, flyAdminSupportDetail, "{\"ticket_id\":\"1\"}")
    if !ok || string(ticket["result"]) != "{\"version\":1,\"view\":\"support_ticket_metadata\",\"ticket\":{\"ticket_id\":\"1\",\"status\":\"open\",\"priority\":true,\"assigned\":true,\"created_at\":\"2026-12-19T07:00:00Z\"}}" {
        t.Fatal("exact support detail did not match metadata-only contract")
    }
    fixtureStep("fixture.disable-support-audit")
    negative(owner, bot, flyAdminSupportDetail, "{\"ticket_id\":\"2\"}")
    readAudit, err := pipe(flyDropFixtureCall{Operation:"fixture.inspect-support-audit"})
    if err != nil || string(readAudit) != "{\"ok\":true,\"reads\":[1]}" {
        t.Fatal("authorized details not audit bound, or list/denied path leaked an audit row")
    }
    if untouched := peek(); string(untouched["state"]) != string(after["state"]) || string(untouched["audit"]) != string(after["audit"]) ||
        string(untouched["balances"]) != string(after["balances"]) || string(untouched["holds"]) != string(after["holds"]) {
        t.Fatal("summary unexpectedly changed unrelated state")
    }
    if raw, err := pipe(flyDropFixtureCall{Operation:"fixture.break-moderation-schema"}); err != nil || string(raw) != "{\"ok\":true}" {
        t.Fatal("could not remove disposable moderation schema")
    }
    if info := status(owner); info == nil ||
        !strings.Contains(info.Message, "\"can_read_moderation_summary\":false") ||
        !strings.Contains(info.Message, "\"can_read_authoritative_drops\":true") {
        t.Fatal("unavailable moderation source produced a capability or altered the drop grant")
    }
    negative(owner, bot, flyAdminModerationSummary, "{}")
    if raw, err := pipe(flyDropFixtureCall{Operation:"fixture.revoke-owner"}); err != nil || string(raw) != "{\"ok\":true}" {
        t.Fatal("could not revoke synthetic owner")
    }
    if status(owner) != nil { t.Fatal("revoked binding still received capability") }
    negative(owner, bot, flyAdminModerationSummary, "{}")
    negative(owner, bot, flyAdminSupportSummary, "{}")
    negative(owner, bot, flyAdminSupportOpen, "{}")
    negative(owner, bot, flyAdminSupportDetail, "{\"ticket_id\":\"1\"}")

    proof := filepath.Join(scratch, "flygram-drop-native-pair.json")
    evidence := map[string]any{
        "fixture": "native-dispatch-and-sealed-pipe-to-disposable-sqlite",
        "natives": "pinned real RPC registration, synthetic native identities",
        "support_metadata_page_and_audited_detail": true, "independent_read_only_support_moderation": true, "audit_count": after["audit"], "state": after["state"],
        "concurrent_web_change_rejected": true, "protected_by_owner_and_session": true,
        "authoritative_draft_list_and_cursor": true, "preview_wrote_nothing": true, "no_native_publication_or_real_accounts": true,
        "same_session_number_different_authorization_rejected": true,
    }
    result, err := json.MarshalIndent(evidence, "", "  ")
    if err != nil { t.Fatal(err) }
    file, err := os.OpenFile(proof, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o600)
    if err != nil { t.Fatal(err) }
    if _, err := file.Write(result); err != nil { _ = file.Close(); t.Fatal(err) }
    if err := file.Close(); err != nil { t.Fatal(err) }
    t.Log("Paired native drop visibility passed: strict carrier, same owner/session, SQLite version and audit")
}
