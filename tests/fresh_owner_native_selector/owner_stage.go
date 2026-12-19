package otpdelivery

import (
	"context"
	"errors"
	"regexp"
	"strings"
)

var flyGramOwnerPhone = regexp.MustCompile(`^[0-9]{7,20}$`)

// NewFlyGramOwnerStageSender is an isolated seam, not registered by telesrv.
// realm must read the proved native store identity; caller/URL names are not proof.
func NewFlyGramOwnerStageSender(enabled bool, phone, expectedRealm string,
	standard, fresh Sender, realm func(context.Context) (string,error)) (Sender,error) {
	if standard == nil {return nil, errors.New("ordinary OTP sender is required")}
	if !enabled {return standard, nil}
	if !flyGramOwnerPhone.MatchString(phone) || expectedRealm == "" || fresh == nil || realm == nil {
		return nil, errors.New("fresh owner selector configuration is incomplete")
	}
	return flyGramOwnerStageSender{phone, expectedRealm, standard, fresh, realm}, nil
}

type flyGramOwnerStageSender struct {
	phone, expectedRealm string
	standard, fresh Sender
	realm func(context.Context) (string,error)
}

func (s flyGramOwnerStageSender) Deliver(ctx context.Context, req Request) (Result,error) {
	if req.Purpose != PurposeLoginSMS || req.Channel != ChannelSMS ||
		strings.TrimPrefix(req.Recipient,"+") != s.phone {
		return s.standard.Deliver(ctx, req)
	}
	current, err := s.realm(ctx)
	if err != nil || current != s.expectedRealm {
		return Result{}, errors.New("fresh owner OTP realm could not be proved")
	}
	// Never fallback to the old sender on a fresh recipient's failed send.
	return s.fresh.Deliver(ctx, req)
}
