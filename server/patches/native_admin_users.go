package rpc

import (
	"context"
	"strconv"
	"strings"

	"github.com/jackc/pgx/v5/pgxpool"

	"telesrv/internal/domain"
)

type flyAdminUserItem struct {
	DisplayName string `json:"display_name"`
	Username    string `json:"username,omitempty"`
	State       string `json:"state"`
}

type flyAdminUsersPage struct {
	Version    int                `json:"version"`
	View       string             `json:"view"`
	Items      []flyAdminUserItem `json:"items"`
	NextBefore string             `json:"next_before,omitempty"`
}

func flyAdminUsersRequest(path string) (int64, bool) {
	const users = flyAdminPrefix + "users"
	if path == users {
		return 0, true
	}
	if raw, ok := strings.CutPrefix(path, users+"/"); ok {
		return flyAdminNumber(raw)
	}
	return 0, false
}

// Native account IDs are used only as read bounds. No phone, about, access
// hash, last-seen, auth or other non-profile column is selected.
const flyAdminUsersQuery = `
WITH page AS MATERIALIZED (
	SELECT u.id, u.first_name, u.last_name
	FROM users u
	WHERE u.id >= $1 AND ($2::bigint=0 OR u.id<$2)
	  AND u.deleted_at IS NULL AND NOT u.is_bot AND NOT u.support
	ORDER BY u.id DESC
	LIMIT $3
)
SELECT p.id, LEFT(BTRIM(CONCAT_WS(' ', p.first_name, p.last_name)), 128),
       COALESCE(public_name.username, '')
FROM page p
LEFT JOIN LATERAL (
	SELECT n.username
	FROM peer_usernames n
	WHERE n.peer_type='user' AND n.peer_id=p.id AND n.active
	  AND n.username ~ '^[A-Za-z0-9_]{1,64}$'
	ORDER BY n.editable DESC, n.sort_order, n.username_lower
	LIMIT 1
) public_name ON true
ORDER BY p.id DESC`

func onFlyAdminUsers(ctx context.Context, pool *pgxpool.Pool, before int64) (flyAdminUsersPage, error) {
	out := flyAdminUsersPage{Version: 1, View: "users", Items: make([]flyAdminUserItem, 0, flyAdminPageSize)}
	rows, err := pool.Query(ctx, flyAdminUsersQuery, domain.UserIDSequenceBase, before, flyAdminPageSize+1)
	if err != nil {
		return out, err
	}
	defer rows.Close()
	var last int64
	for rows.Next() {
		if len(out.Items) == flyAdminPageSize {
			// Return only the key of an item already in this page, never a
			// hidden user ID or the extra row that indicates another page.
			out.NextBefore = strconv.FormatInt(last, 10)
			break
		}
		var item flyAdminUserItem
		if err := rows.Scan(&last, &item.DisplayName, &item.Username); err != nil {
			return out, err
		}
		item.State = "registered"
		out.Items = append(out.Items, item)
	}
	return out, rows.Err()
}
