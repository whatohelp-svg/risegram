"""Align the pinned upstream fixture with the separate welcome message on each login.

This script runs exclusively in the disposable native CI checkout. Count every
message, including each welcome, and retain the read watermark across sign-ins.
"""
from pathlib import Path

path = Path("internal/store/postgres/auth_login_integration_test.go")
text = path.read_text()
assert "s.recordWelcomeMessage(ctx, existing)" in Path("internal/app/auth/service.go").read_text()
start = text.index("func TestAuthSendCodeOfficialLoginMessagePreservesReadWatermarkBeforeSignInPostgres(")
head, test = text[:start], text[start:]
for old, new in [
    ("if read.MaxID != first.ID ||", "if read.MaxID != first.ID+1 ||"),
    ("read, first.ID)", "read, first.ID+1)"),
    ("secondID := first.ID + 1", "secondID := first.ID + 2"),
    ("assertOfficialDialog(secondID, first.ID, 1)", "assertOfficialDialog(secondID, first.ID+1, 1)"),
    ("assertOfficialDialog(secondID, first.ID, 1)", "assertOfficialDialog(secondID+1, first.ID+1, 2)"),
    ("thirdID := first.ID + 2", "thirdID := first.ID + 4"),
    ("assertOfficialDialog(thirdID, first.ID, 2)", "assertOfficialDialog(thirdID, first.ID+1, 3)"),
    ("assertOfficialDialog(thirdID, first.ID, 2)", "assertOfficialDialog(thirdID+1, first.ID+1, 4)"),
]:
    if old not in test:
        raise RuntimeError(f"unexpected upstream login fixture: {old}")
    test = test.replace(old, new, 1)
path.write_text(head + test)
