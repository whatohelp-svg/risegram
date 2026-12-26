"""Normalize Android's explicit clear marker only on updatePasswordSettings.
The account service still validates the current password before any mutation.
"""
from pathlib import Path

p = Path("internal/rpc/account.go")
s = p.read_text()
anchor = "input, err := domainPasswordInputSettings(req.NewSettings)"
assert s.count(anchor) == 1
p.write_text(s.replace(anchor, "input, err := flyPasswordUpdateSettings(req.NewSettings)"))
