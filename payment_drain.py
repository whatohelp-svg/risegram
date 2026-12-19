"""Old-generation checkout fence. No changes to paid-update processing."""
import os


def old_payment_drain_active() -> bool:
    """When explicitly enabled, refuse new invoices and all new checkouts."""
    return os.environ.get("FLYGRAM_OLD_PAYMENT_DRAIN") == "1"
