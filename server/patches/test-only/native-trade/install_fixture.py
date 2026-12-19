"""Add a test-only FlyGram checkpoint to the exact pinned native fixture."""
from pathlib import Path
import shutil
import sys

root = Path(sys.argv[1]).resolve()
here = Path(__file__).resolve().parent
dest = root / "internal/store/postgres"
fixture = dest / "star_gift_lifecycle_integration_test.go"
anchor = "\ttransferred, err := lifecycle.TransferStarGift(ctx, domain.StarGiftTransferRequest{ActorUserID: resaleBuyer.ID,"
hook = """
	t.Run("FlyGramNativeTradeOuterRollback", func(t *testing.T) {
		flyGramNativeTradeRollbackFixture(t, ctx, pool, lifecycle, domain.StarGiftTransferRequest{
			ActorUserID: resaleBuyer.ID,
			Ref: domain.SavedStarGiftRef{Owner: domain.Peer{Type: domain.PeerTypeUser, ID: resaleBuyer.ID}, MsgID: resold.Saved.MsgID},
			To: ownerPeer, ChargeStars: 25, FormID: 11005, CommandKey: "flygram-trade-fixture-gift-" + suffix, Date: now + 144,
		}, resold.Unique.ID, resold.Saved.ID)
	})

"""
text = fixture.read_text(encoding="utf-8")
if text.count(anchor) != 1:
    raise RuntimeError("pinned native fixture checkpoint changed")
fixture.write_text(text.replace(anchor, hook + anchor, 1), encoding="utf-8")
shutil.copyfile(here / "flygram_native_trade_fixture_test.go", dest / "flygram_native_trade_fixture_test.go")
