"""Wire user listing without rewriting the versioned admin source in git."""
from pathlib import Path

TARGET = Path("internal/rpc/flygram_native_admin.go")
source = TARGET.read_text(encoding="utf-8")


def patch(before, after):
    global source
    if source.count(before) != 1:
        raise RuntimeError("native admin users hook requires the pinned admin router")
    source = source.replace(before, after, 1)


patch(
    '\tview, before, ok := flyAdminRequest(path)\n',
    '\tview, before, ok := flyAdminRequest(path)\n'
    '\tif boundary, usersOK := flyAdminUsersRequest(path); usersOK {\n'
    '\t\tview, before, ok = "users", boundary, true\n'
    '\t}\n',
)
patch('"can_read_drops":true', '"can_read_drops":true,"can_read_users":true')
patch(
    '\t} else if isPreview {',
    '\t} else if view == "users" {\n'
    '\t\tout, err := onFlyAdminUsers(ctx, flyAdmin.pool, before)\n'
    '\t\tif err != nil {\n'
    '\t\t\treturn nil, internalErr()\n'
    '\t\t}\n'
    '\t\tbody, err = json.Marshal(out)\n'
    '\t\tif err != nil {\n'
    '\t\t\treturn nil, internalErr()\n'
    '\t\t}\n'
    '\t} else if isPreview {',
)
TARGET.write_text(source, encoding="utf-8")
