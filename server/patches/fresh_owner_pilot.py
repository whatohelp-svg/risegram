"""Exact anchored overlay; no legacy source changes unless switch is set at runtime."""
from pathlib import Path

p = Path("/src/cmd/telesrv/main.go")
text = p.read_text()
old = """	if cfg.PhoneCodeDeliveryProvider == "webhook" {
		phoneCodeSender = webhookSender
		accountOptions = append(accountOptions, account.WithPhoneCodeDelivery(phoneCodeSender, cfg.PhoneCodeLength))
	}"""
new = """	if cfg.PhoneCodeDeliveryProvider == "webhook" {
		phoneCodeSender = webhookSender
	}
	phoneCodeSender, err = setupFreshOwnerPilot(ctx, phoneCodeSender, pool, cfg.LoginEmailEnable)
	if err != nil {
		return fmt.Errorf("fresh owner OTP pilot: %w", err)
	}
	if phoneCodeSender != nil {
		accountOptions = append(accountOptions, account.WithPhoneCodeDelivery(phoneCodeSender, cfg.PhoneCodeLength))
	}"""
if text.count(old) != 1:
    raise RuntimeError("pinned native phone sender startup anchor mismatch")
text = text.replace(old,new)
anchor = "	migrationStatus, err := postgres.MigrateAndStatus(cfg.PostgresDSN)"
if text.count(anchor) != 1:
    raise RuntimeError("pinned native pre-migration anchor mismatch")
text = text.replace(anchor, """	if err := proveFreshOwnerPilotBeforeMigrations(ctx, cfg.PostgresDSN, cfg.LoginEmailEnable); err != nil {
		return fmt.Errorf("fresh owner OTP pilot preflight: %w", err)
	}
""" + anchor)
p.write_text(text)
