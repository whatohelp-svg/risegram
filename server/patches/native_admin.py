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

handler = 'func (r *Router) onBotsSendCustomRequest(ctx context.Context, req *tg.BotsSendCustomRequestRequest) (*tg.DataJSON, error) {'
patch('internal/rpc/bots_longtail.go', handler, handler + '''
    if req != nil && req.CustomMethod == "flygram.v145" {
        return r.flyAction(ctx, req.Params.Data)
    }''')
patch('cmd/telesrv/main.go', 'rpc.InitFlyGramNativeAdmin(pool)',
      'rpc.InitFlyGramNativeAdmin(pool)\n\trpc.InitFly145(ctx, pool, cfg.WalletInternalTransfers)')
patch('internal/rpc/help_app_update.go', 'Text:     resolved.Text,', 'Text:     flyUpdateText(resolved.Text),')

patch("cmd/telesrv/main.go", "rpc.InitFly145(ctx, pool, cfg.WalletInternalTransfers)", """rpc.InitFly145(ctx, pool, cfg.WalletInternalTransfers)
    if pool != nil && pool.Config().ConnConfig.Database == "flygram_fresh" {
        if err := rpc.SeedSantaBear(ctx, pool, blobBackend, cfg.DC); err != nil {
            logger.Warn("Santa Bear catalog import failed", zap.Error(err))
        } else {
            giftsService.InvalidateStarGiftCatalog()
        }
    }""")
