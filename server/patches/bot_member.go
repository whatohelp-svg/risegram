package rpc

import (
	"context"
	"errors"
	"strconv"
	"strings"

	"telesrv/internal/domain"
)

// BotAPIChatMember checks the calling bot's own access before looking up
// another user's membership, including on publicly discoverable channels.
func (r *Router) BotAPIChatMember(ctx context.Context, botID int64, chat string, userID int64) (domain.User, domain.ChannelMember, error) {
	var user domain.User
	var member domain.ChannelMember
	if r.deps.Channels == nil || r.deps.Users == nil || botID <= 0 || userID <= 0 {
		return user, member, domain.ErrChannelInvalid
	}
	var cid int64
	if strings.HasPrefix(chat, "@") {
		channel, found, err := r.deps.Channels.ResolvePublicUsername(ctx, botID, chat[1:])
		if err != nil {
			return user, member, err
		}
		if !found {
			return user, member, domain.ErrChannelInvalid
		}
		cid = channel.ID
	} else {
		id, err := strconv.ParseInt(chat, 10, 64)
		peer, ok := botAPIPeerFromChatID(id)
		if err != nil || !ok || peer.Type != domain.PeerTypeChannel {
			return user, member, domain.ErrChannelInvalid
		}
		cid = peer.ID
	}
	self, err := r.deps.Channels.GetParticipant(ctx, botID, cid, botID)
	if errors.Is(err, domain.ErrUserNotParticipant) {
		return user, member, domain.ErrChannelPrivate
	}
	if err != nil {
		return user, member, err
	}
	if self.Guest || self.Status != domain.ChannelMemberActive ||
		(userID != botID && self.Role != domain.ChannelRoleAdmin && self.Role != domain.ChannelRoleCreator) {
		return user, member, domain.ErrChannelPrivate
	}
	member = self
	if botID != userID {
		member, err = r.deps.Channels.GetParticipant(ctx, botID, cid, userID)
		if errors.Is(err, domain.ErrUserNotParticipant) {
			member = domain.ChannelMember{ChannelID:cid, UserID:userID, Status:domain.ChannelMemberLeft}
		} else if err != nil {
			return user, member, err
		}
	}
	user, found, err := r.deps.Users.ByID(ctx,botID,userID)
	if err == nil && !found {
		err = domain.ErrUserNotFound
	}
	return user, member, err
}
