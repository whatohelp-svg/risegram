package botapi

import (
	"context"
	"errors"
	"net/http"
	"strconv"
	"strings"
	"time"

	"telesrv/internal/domain"
)

type flyMemberGateway interface {
	BotAPIChatMember(context.Context, int64, string, int64) (domain.User, domain.ChannelMember, error)
}

func (h *handler) flyGetChatMember(w http.ResponseWriter, r *http.Request, botID int64) {
	values, err := requestValues(r)
	chat := strings.TrimSpace(values["chat_id"])
	if err != nil || chat == "" {
		writeAPIError(w, 400, "CHAT_ID_INVALID")
		return
	}
	id, err := strconv.ParseInt(values["user_id"],10,64)
	if err != nil || id <= 0 {
		writeAPIError(w, 400, "USER_ID_INVALID")
		return
	}
	gateway, ok := h.gateway.(flyMemberGateway)
	if !ok {
		writeAPIError(w, 503, "SERVICE_UNAVAILABLE")
		return
	}
	user, m, err := gateway.BotAPIChatMember(r.Context(), botID, chat, id)
	if err != nil {
		switch {
		case errors.Is(err, domain.ErrChannelPrivate):
			writeAPIError(w, 403, "CHAT_ADMIN_REQUIRED")
		case errors.Is(err, domain.ErrChannelInvalid), errors.Is(err, domain.ErrUsernameInvalid):
			writeAPIError(w, 400, "CHAT_ID_INVALID")
		case errors.Is(err, domain.ErrUserNotFound):
			writeAPIError(w, 400, "USER_ID_INVALID")
		default:
			writeAPIError(w, 500, "INTERNAL_ERROR")
		}
		return
	}
	out := map[string]any{"user":apiUser(user),"status":"left"}
	switch m.Status {
	case domain.ChannelMemberActive:
		if !m.Guest {
			out["status"] = "member"
			switch m.Role {
			case domain.ChannelRoleCreator:
				out["status"] = "creator"
			case domain.ChannelRoleAdmin:
				out["status"] = "administrator"
				out["can_manage_chat"] = true
				out["can_invite_users"] = m.AdminRights.InviteUsers
				out["can_delete_messages"] = m.AdminRights.DeleteMessages
				out["can_restrict_members"] = m.AdminRights.BanUsers
			default:
				b := m.BannedRights
				if b != (domain.ChannelBannedRights{}) && (b.UntilDate == 0 || int64(b.UntilDate) > time.Now().Unix()) {
					out["status"], out["is_member"], out["until_date"] = "restricted", true, b.UntilDate
				}
			}
		}
	case domain.ChannelMemberBanned, domain.ChannelMemberKicked:
		out["status"], out["until_date"] = "kicked", m.BannedRights.UntilDate
	}
	writeAPIOK(w, out)
}

// Only incoming, native service messages can represent a deposit. A forwarded
// gift card, a refunded transfer or an upgrade is not a new owned gift.
func flyGiftMedia(msg domain.Message) map[string]any {
	if msg.Out || msg.Forward != nil || msg.Peer.Type != domain.PeerTypeUser || msg.From != msg.Peer ||
        msg.From.ID <= 0 || msg.ID <= 0 || msg.OwnerUserID <= 0 || msg.Media == nil ||
		msg.Media.Kind != domain.MessageMediaKindService || msg.Media.ServiceAction == nil {
		return nil
	}
	action := msg.Media.ServiceAction
	owned := strconv.Itoa(msg.ID)
	switch action.Kind {
	case domain.MessageServiceActionStarGiftUnique:
		a := action.StarGiftUnique
		if a == nil || a.FromUserID != msg.From.ID || !a.Transferred || a.Refunded || a.Gift.ID <= 0 ||
			a.Gift.Owner != (domain.Peer{Type:domain.PeerTypeUser,ID:msg.OwnerUserID}) {
			return nil
		}
		g := a.Gift
		attr := func(x domain.StarGiftCollectibleAttribute) map[string]any {
			data := map[string]any{"name":x.Name, "rarity_per_mille":x.RarityPermille}
			if x.Document != nil {data["sticker"] = apiSticker(*x.Document)}
			return data
		}
		bg := attr(g.Backdrop)
		bg["colors"] = map[string]int{"center_color":g.Backdrop.CenterColor, "edge_color":g.Backdrop.EdgeColor,
			"symbol_color":g.Backdrop.PatternColor, "text_color":g.Backdrop.TextColor}
		gift := map[string]any{"id":strconv.FormatInt(g.ID,10),"base_id":strconv.FormatInt(g.GiftID,10),
			"base_name":g.Title,"name":g.Slug,"number":g.Num,"model":attr(g.Model),"symbol":attr(g.Pattern),"backdrop":bg}
		return map[string]any{"unique_gift":map[string]any{"gift":gift,"origin":"transfer","owned_gift_id":owned,"transfer_star_count":a.TransferStars}}
	case domain.MessageServiceActionStarGift:
		a := action.StarGift
		if a == nil || a.FromUserID != msg.From.ID || a.GiftID <= 0 || a.Converted || a.PeerUserID != msg.OwnerUserID {
			return nil
		}
		gift := map[string]any{"id":strconv.FormatInt(a.GiftID,10),"star_count":a.Stars,"name":a.Title}
		if a.Sticker != nil {gift["sticker"] = apiSticker(*a.Sticker)}
		return map[string]any{"gift":map[string]any{"gift":gift,"owned_gift_id":owned,
			"convert_star_count":a.ConvertStars,"text":a.Message,"is_private":a.NameHidden}}
	}
	return nil
}
