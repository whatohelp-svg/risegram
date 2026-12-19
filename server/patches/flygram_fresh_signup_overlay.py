"""Apply exact fresh signup hooks against pinned production-shaped Go layout."""
from pathlib import Path
import sys
root=Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/src")
def change(text,old,new):
    if text.count(old)!=1:raise RuntimeError("pinned fresh signup source anchor mismatch: "+old[:80])
    return text.replace(old,new)
auth=root/"internal/app/auth/service.go"
s=auth.read_text()
s=change(s,"type Service struct {","type Service struct {\n\tflygramFreshSignup FlyGramFreshSignupCommitter")
anchor="\tu, err := s.users.Create(ctx, newUser)"
s=change(s,anchor,"""	if s.flygramFreshSignup != nil && s.flygramFreshSignup.HandlesPhone(phone) {
		if rec.Channel != codeChannelSMS || rec.DeliveryID == "" || rec.VerifiedEmail ||
			strings.TrimSpace(rec.PendingEmail) != "" {
			return domain.User{}, domain.Message{}, ErrCodeInvalid
		}
		if s.authKeys != nil {
			key, found, err := s.authKeys.Get(ctx, auth.AuthKeyID)
			if err != nil {
				return domain.User{}, domain.Message{}, err
			}
			if !found || key.ExpiresAt != 0 {
				return domain.User{}, domain.Message{}, ErrAuthKeyPermEmpty
			}
		}
		u, err := s.flygramFreshSignup.CommitVerifiedSignup(ctx, auth, newUser, rec.DeliveryID)
		if err != nil {
			return domain.User{}, domain.Message{}, err
		}
		s.recordWelcomeMessage(ctx, u)
		return u, domain.Message{}, nil
	}
"""+anchor)
auth.write_text(s)
main=root/"cmd/telesrv/main.go"
s=main.read_text()
anchor="\tmigrationStatus, err := postgres.MigrateAndStatus(cfg.PostgresDSN)"
s=change(s,anchor,"""	if err := validateFreshCompletionBoot(ctx,cfg.PostgresDSN,cfg.PhoneCodeDeliveryProvider,cfg.OTPWebhookURL,cfg.OTPWebhookSecret); err != nil {
		return err
	}
"""+anchor)
anchor="\tauthService := auth.NewService(userStore, authzStore, codeStore, authKeyGetBatchStore, tempAuthKeyStore, cfg.DevAuthCode,"
s=change(s,anchor,"""	freshSignup, err := freshCompletionStore(ctx,pool)
	if err != nil {return err}
	freshPipe, err := newNativeFreshBridge(pool,freshSignup,phoneCodeSender,
		os.Getenv("FLYGRAM_FRESH_ORDINARY_OTP_URL"),os.Getenv("FLYGRAM_FRESH_ORDINARY_OTP_KEY"))
	if err != nil {return err}
	authPhoneSender := phoneCodeSender
	if freshPipe != nil {authPhoneSender=freshPipe}
"""+anchor+"\n\tauth.WithFlyGramFreshSignupCommitter(freshSignup),")
s=change(s,"\tauth.WithPhoneCodeDelivery(phoneCodeSender, cfg.PhoneCodeLength),",
 "\tauth.WithPhoneCodeDelivery(authPhoneSender, cfg.PhoneCodeLength),")
s=change(s,'\t\tOnServing: func(_ net.Addr) {\n\t\t\tlogger.Info("telesrv server ready",',
 '\t\tOnServing: func(_ net.Addr) {\n\t\t\tfreshPipe.ListenReady(ctx)\n\t\t\tlogger.Info("telesrv server ready",')
main.write_text(s)
