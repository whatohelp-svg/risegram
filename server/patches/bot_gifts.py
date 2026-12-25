"""Apply Bot API routes and transactional gift delivery to the pinned upstream."""
from pathlib import Path


def replace(path, before, after):
    p = Path("internal") / path
    src = p.read_text()
    if src.count(before) != 1:
        raise RuntimeError(f"unexpected upstream in {path}: {before!r}")
    p.write_text(src.replace(before, after))


replace("botapi/server.go", 'case "getchatmenubutton":', '''case "getchatmember":
        h.flyGetChatMember(w, r, botID)
    case "getchatmenubutton":''')
replace("botapi/projection.go", "if apiSuccessfulPayment(msg.Media) != nil {",
        "if apiSuccessfulPayment(msg.Media) != nil || flyGiftMedia(msg) != nil {")
replace("botapi/projection.go", "media := apiMessageMedia(msg.Media, userByID, channelByID)",
        """for key, value := range flyGiftMedia(msg) {
            out[key] = value
        }
        media := apiMessageMedia(msg.Media, userByID, channelByID)""")
replace("rpc/botapi_update_queue.go", "case domain.MessageServiceActionPayment:", """
        case domain.MessageServiceActionStarGift:
            a := media.ServiceAction.StarGift
            return a != nil && a.GiftID > 0 && !a.Converted
        case domain.MessageServiceActionStarGiftUnique:
            a := media.ServiceAction.StarGiftUnique
            return a != nil && a.Gift.ID > 0 && a.Transferred && !a.Refunded
        case domain.MessageServiceActionPayment:""")
replace("rpc/payments_star_gift_lifecycle.go", "users := r.usersForMessageUpdate(ctx, viewerID, message)",
        """users := r.usersForMessageUpdate(ctx, viewerID, message)
        for _, peer := range users {
            if u, ok := peer.(*tg.User); ok && u.Bot && u.ID == send.RecipientMessage.OwnerUserID && !send.Duplicate {
                r.notifyBotAPIUpdate(u.ID)
            }
        }""")
hook = """if err := flyEnqueueGift(ctx, tx, sent); err != nil {
                return err
            }
            """
for file, anchor in [
    ("star_gift_purchase.go", "return s.insertStarGiftPurchaseCommand(ctx, tx, req, result.Saved.ID, result.Gift.Stars+result.Saved.PrepaidUpgradeStars, result.Balance.Balance)"),
    ("star_gift_lifecycle.go", "if sourceSaved.Owner.Type == domain.PeerTypeUser {\n\t\t\t\t_, err := s.retireUserStarGiftMessagesTx(ctx, tx, sourceSaved, result.Unique, req.Date)"),
]:
    replace("store/postgres/" + file, anchor, hook + anchor)
