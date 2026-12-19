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
	if flyGramNativeApprovalGateEnabled() {
		t.Run("FlyGramNativeApprovalGate", func(t *testing.T) {
			flyGramNativeApprovalGateFixture(t, ctx, pool, lifecycle, domain.StarGiftTransferRequest{
				ActorUserID: resaleBuyer.ID,
				Ref: domain.SavedStarGiftRef{Owner: domain.Peer{Type: domain.PeerTypeUser, ID: resaleBuyer.ID}, MsgID: resold.Saved.MsgID},
				To: ownerPeer, ChargeStars: 25, FormID: 11005, CommandKey: "flygram-approval-gate-" + suffix, Date: now + 144,
			}, resold.Unique.ID, resold.Saved.ID)
		})
		return // the approval checkpoint committed the fixture gift; stop before the original transfer
	}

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
for name in ("flygram_native_trade_fixture_test.go", "flygram_native_approval_gate_test.go", "flygram_native_draft_fixture_test.go"):
    shutil.copyfile(here / name, dest / name)
shutil.copyfile(here / "flygram_native_trade_actor_test.go", root / "internal/rpc/flygram_native_trade_actor_test.go")
