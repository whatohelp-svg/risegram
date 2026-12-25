package postgres

import (
	"context"

	"github.com/jackc/pgx/v5"
	"telesrv/internal/domain"
)

// Called inside the purchase or transfer transaction, after ownership is recorded.
// The Bot API update store deduplicates by the recipient's message.
func flyEnqueueGift(ctx context.Context, tx pgx.Tx, sent domain.SendPrivateTextResult) error {
	msg := sent.RecipientMessage
	if sent.Duplicate || msg.Out || msg.ID <= 0 || msg.OwnerUserID <= 0 || domain.IsSystemUserID(msg.OwnerUserID) {
		return nil
	}
	var bot bool
	if err := tx.QueryRow(ctx, "SELECT EXISTS(SELECT 1 FROM bots WHERE bot_user_id=$1)",msg.OwnerUserID).Scan(&bot); err != nil || !bot {
		return err
	}
	_, _, err := NewBotAPIUpdateStore(tx).EnqueueBotAPIUpdate(ctx, domain.EnqueueBotAPIUpdateRequest{
		BotUserID:msg.OwnerUserID, Kind:domain.BotAPIUpdateMessage, Peer:msg.Peer,
		MessageID:msg.ID, SourcePts:sent.RecipientEvent.Pts, Date:msg.Date,
	})
	return err
}
