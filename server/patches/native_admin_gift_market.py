"""Add a single read-only aggregate route behind the existing admin gate."""
from pathlib import Path

target = Path("internal/rpc/flygram_native_admin.go")
source = target.read_text(encoding="utf-8")


def patch(before, after):
    global source
    if source.count(before) != 1:
        raise RuntimeError("native gift market hook requires the pinned admin router")
    source = source.replace(before, after, 1)


patch(
    '\tview, before, ok := flyAdminRequest(path)\n',
    '\tview, before, ok := flyAdminRequest(path)\n'
    '\tif path == flyAdminGiftMarketPath {\n'
    '\t\tview, ok = "gift_market", true\n'
    '\t}\n',
)
patch('"can_read_drops":true', '"can_read_drops":true,"can_read_gift_market":true')
patch(
    '\t} else if isPreview {',
    '\t} else if view == "gift_market" {\n'
    '\t\tout, err := onFlyAdminGiftMarket(ctx, flyAdmin.pool)\n'
    '\t\tif err != nil {\n'
    '\t\t\treturn nil, internalErr()\n'
    '\t\t}\n'
    '\t\tbody, err = json.Marshal(out)\n'
    '\t\tif err != nil {\n'
    '\t\t\treturn nil, internalErr()\n'
    '\t\t}\n'
    '\t} else if isPreview {',
)
target.write_text(source, encoding="utf-8")
