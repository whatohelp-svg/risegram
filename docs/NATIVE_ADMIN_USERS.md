# Native FlyGram admin: Users (read-only)
The version 1 native route is `flygram.admin.v1/users` or
`flygram.admin.v1/users/<next_before>` via `help.getDeepLinkInfo`.
The existing native status gate adds `can_read_users:true` only in an image
with this overlay present; each listing runs behind the same verified
two-account allowlist, native checks, timeout and rate limit as status/drops.

Response: `{"version":1,"view":"users","items":[{"display_name":"Name","username":"PublicName","state":"registered"}],"next_before":"1780243200"}`.
`username` is omitted unless an active eligible public registry row exists.
`next_before` is omitted on the last page; it is the bounded native key of
the last returned row, not a hidden row. It does not convey authorization.
No per-row ID, phone, access hash, login, online state, session, IP, chat,
or token fields are returned. Registered means non-deleted ordinary humans,
not moderation status; systems, bots and support rows are discarded.
The query returns at most 20 rows, ordered by descending eligible native ID.

`native_admin.go` is not changed in git; the guarded build-time users overlay
adds two narrow hooks and advertises the capability. The synthetic CI
dispatches the same MTProto RPC constructor and tests route, schema, both
pages and authorization without accessing a live user store. It does not
publish, deploy, or install anything on the live server.
