"""Integrate FlyGram's scoped read-only panel into the pinned native router."""
from pathlib import Path


def patch(path, before, after):
    p = Path(path)
    source = p.read_text()
    if source.count(before) != 1:
        raise RuntimeError(f"Unexpected native admin patch target: {path}")
    p.write_text(source.replace(before, after, 1))


patch(
    "internal/rpc/help.go",
    "\t\t_ = path\n\n\t\treturn &tg.HelpDeepLinkInfoEmpty{}, nil",
    "\t\treturn r.onFlyGramNativeAdmin(ctx, path)",
)
patch(
    "cmd/telesrv/main.go",
    "\trpc.InitRiseGramGiftValuePreferences(pool)\n",
    "\trpc.InitRiseGramGiftValuePreferences(pool)\n\trpc.InitFlyGramNativeAdmin(pool)\n",
)
