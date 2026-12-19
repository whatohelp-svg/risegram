// This fixture is copied into the pinned source tree only by the isolated test.
package rpc

import (
    "context"
    "encoding/json"
    "fmt"
    "io"
    "regexp"
    "strconv"
    "strings"

    "github.com/iamxvbaba/td/tg"
    "telesrv/internal/domain"
)

const flyDropVisibilityPrefix = "flygram.admin.drop-visibility.v1."
const flyDropVisibilityList = flyDropVisibilityPrefix + "list"
const flyDropVisibilityDetails = flyDropVisibilityPrefix + "details"
const flyDropVisibilityPrepare = flyDropVisibilityPrefix + "prepare"
const flyDropVisibilityConfirm = flyDropVisibilityPrefix + "confirm"

var flyDropFixtureConfirmation = regexp.MustCompile("^[A-Za-z0-9_-]{35,64}$")

type flyDropFixtureCall struct {
    Operation string `json:"operation"`
    NativeID int64 `json:"native_id,omitempty"`
    Session string `json:"session,omitempty"`
    Cursor int64 `json:"before_id,omitempty"`
    DropID int64 `json:"drop_id,omitempty"`
    Enabled *bool `json:"enabled,omitempty"`
    Confirmation string `json:"confirmation_id,omitempty"`
}

type flyDropFixtureTransport struct {
    owners [2]int64
    botID int64
    sessionReference func(actor int64, origin [8]byte, authorization [8]byte, session int64) string
    call func(flyDropFixtureCall) (json.RawMessage, error)
}

var flyDropVisibilityFixture *flyDropFixtureTransport

func flyDropFixtureFields(raw string) (map[string]json.RawMessage, error) {
    if len(raw) < 2 || len(raw) > 512 {
        return nil, fmt.Errorf("invalid fixture request size")
    }
    d := json.NewDecoder(strings.NewReader(raw))
    first, err := d.Token()
    if err != nil || first != json.Delim('{') {
        return nil, fmt.Errorf("expected object")
    }
    fields := make(map[string]json.RawMessage, 2)
    for d.More() {
        token, err := d.Token()
        key, ok := token.(string)
        if err != nil || !ok || fields[key] != nil || len(fields) >= 2 {
            return nil, fmt.Errorf("unexpected or duplicate field")
        }
        var value json.RawMessage
        if err := d.Decode(&value); err != nil {
            return nil, err
        }
        fields[key] = value
    }
    last, err := d.Token()
    if err != nil || last != json.Delim('}') {
        return nil, fmt.Errorf("invalid object")
    }
    if _, err := d.Token(); err != io.EOF {
        return nil, fmt.Errorf("trailing JSON payload")
    }
    return fields, nil
}

func flyDropFixtureRequest(method, raw string) (flyDropFixtureCall, error) {
    fields, err := flyDropFixtureFields(raw)
    var call flyDropFixtureCall
    if err != nil {
        return call, err
    }
    switch method {
    case flyDropVisibilityList:
        if len(fields) == 1 {
            var cursor string
            if json.Unmarshal(fields["before_id"], &cursor) != nil {
                return call, fmt.Errorf("invalid draft cursor")
            }
            parsed, err := strconv.ParseInt(cursor, 10, 64)
            if err != nil || parsed <= 0 || strconv.FormatInt(parsed, 10) != cursor {
                return call, fmt.Errorf("invalid draft cursor")
            }
            call.Cursor = parsed
        } else if len(fields) != 0 {
            return call, fmt.Errorf("unexpected list fields")
        }
        call.Operation = "list"
    case flyDropVisibilityDetails:
        var id string
        if len(fields) != 1 || json.Unmarshal(fields["drop_id"], &id) != nil {
            return call, fmt.Errorf("expected exactly one draft ID")
        }
        parsed, err := strconv.ParseInt(id, 10, 64)
        if err != nil || parsed <= 0 || strconv.FormatInt(parsed, 10) != id {
            return call, fmt.Errorf("invalid authoritative draft ID")
        }
        call.Operation, call.DropID = "details", parsed
    case flyDropVisibilityPrepare:
        var id string
        var enabled bool
        enabledRaw := string(fields["enabled"])
        if len(fields) != 2 || json.Unmarshal(fields["drop_id"], &id) != nil ||
            !(enabledRaw == "true" || enabledRaw == "false") || json.Unmarshal(fields["enabled"], &enabled) != nil ||
            len(id) == 0 || len(id) > 19 || id[0] < '1' || id[0] > '9' {
            return call, fmt.Errorf("expected authoritative draft ID and boolean")
        }
        parsed, err := strconv.ParseInt(id, 10, 64)
        if err != nil || parsed <= 0 || strconv.FormatInt(parsed, 10) != id {
            return call, fmt.Errorf("invalid authoritative draft ID")
        }
        call.Operation, call.DropID, call.Enabled = "prepare", parsed, &enabled
    case flyDropVisibilityConfirm:
        if len(fields) != 1 || json.Unmarshal(fields["confirmation_id"], &call.Confirmation) != nil ||
            !flyDropFixtureConfirmation.MatchString(call.Confirmation) {
            return call, fmt.Errorf("expected only the opaque confirmation ID")
        }
        call.Operation = "confirm"
    default:
        return call, fmt.Errorf("unsupported reserved method")
    }
    return call, nil
}

func (r *Router) onFlyDropVisibilityFixture(ctx context.Context, req *tg.BotsInvokeWebViewCustomMethodRequest) (*tg.DataJSON, error) {
    settings := flyDropVisibilityFixture
    if req == nil || settings == nil || settings.botID <= 0 || settings.call == nil || settings.sessionReference == nil || settings.owners[0] <= 0 ||
        settings.owners[1] <= 0 || settings.owners[0] == settings.owners[1] || r.deps.Users == nil || r.deps.AccountFreeze == nil {
        return nil, methodInvalidErr()
    }
    actor, authorized, err := r.currentUserID(ctx)
    sessionID, sessionBound := SessionIDFrom(ctx)
    authorizationID, authorizationBound := AuthKeyIDFrom(ctx)
    rawOrigin, originBound := RawAuthKeyIDFrom(ctx)
    if err != nil || !authorized || !sessionBound || sessionID == 0 || !authorizationBound ||
        authorizationID == ([8]byte{}) || !originBound || rawOrigin == ([8]byte{}) ||
        (actor != settings.owners[0] && actor != settings.owners[1]) {
        return nil, methodInvalidErr()
    }
    user, found, err := r.deps.Users.ByID(ctx, actor, actor)
    if err != nil || !found || user.ID != actor || user.Deleted || user.Bot {
        return nil, methodInvalidErr()
    }
    freeze, found, err := r.deps.AccountFreeze.AccountFreeze(ctx, actor)
    if err != nil || (found && freeze.Frozen) {
        return nil, methodInvalidErr()
    }
    call, err := flyDropFixtureRequest(req.CustomMethod, req.Params.Data)
    if err != nil {
        return nil, methodInvalidErr()
    }
    bot, err := r.resolveBotUserForViewer(ctx, actor, req.Bot)
    if err != nil || bot.ID != settings.botID {
        return nil, methodInvalidErr()
    }
    // Use an opaque lookup bound to the authenticated origin, canonical
    // authorization and session. Canonical authorization can be recovered
    // for an already-bound session; never take that as origin evidence.
    // No auth identity bytes, token or raw attributes enter the pipe.
    call.NativeID = actor
    call.Session = settings.sessionReference(actor, rawOrigin, authorizationID, sessionID)
    if call.Session == "" {
        return nil, methodInvalidErr()
    }
    raw, err := settings.call(call)
    if err != nil || !json.Valid(raw) {
        return nil, methodInvalidErr()
    }
    return &tg.DataJSON{Data: string(raw)}, nil
}

type flyDropFixtureFreeze struct {
    frozen int64
}

func (f *flyDropFixtureFreeze) AccountFreeze(_ context.Context, actor int64) (domain.AccountFreeze, bool, error) {
    return domain.AccountFreeze{Frozen: f.frozen == actor}, true, nil
}
