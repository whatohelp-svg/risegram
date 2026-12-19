"""Synthetic-only NFT retirement dependency classifier. No database, network or writer."""
from dataclasses import asdict, dataclass
from hashlib import sha256
from hmac import compare_digest
from json import dumps


@dataclass(frozen=True)
class ExpectedGift:
    unique_id: int
    owner_type: str
    owner_id: int
    saved_id: int


@dataclass(frozen=True)
class GiftSnapshot:
    identity: ExpectedGift
    source: str                # "flygram_internal" means verified provenance, not inferred from a blank wallet
    unique_state: str          # "unburned" or "burned"
    saved_lifecycle: str       # "active", "exported", etc.
    active_saved_count: int
    owner_address: str
    gift_address: str
    host_id: int
    listings: int
    collections: int
    profile_emoji_refs: int
    wallet_layout_refs: int
    public_link_edits: int
    live_message_projections: int
    pending_offers: int
    unsettled_offer_funds: int
    withdrawal_records: int    # any record is conservatively excluded pending separate review
    dependency_read_complete: bool
    dependency_fingerprint: str  # digest of canonical concrete IDs/row versions, not counts


def _valid_identity(value: ExpectedGift) -> bool:
    return (value.owner_type in ("user", "channel") and all(
        type(x) is int and 0 < x <= 2**63 - 1
        for x in (value.unique_id, value.owner_id, value.saved_id)
    ))


def classify(asset: GiftSnapshot) -> tuple[str, ...]:
    """Return every blocker; no blockers means eligible only for isolated proving."""
    identity = asset.identity
    blockers: list[str] = []
    if not _valid_identity(identity):
        blockers.append("invalid_identity")
    if (asset.dependency_read_complete is not True
            or type(asset.dependency_fingerprint) is not str
            or len(asset.dependency_fingerprint) != 64
            or any(ch not in '0123456789abcdef' for ch in asset.dependency_fingerprint)):
        blockers.append("incomplete_dependencies")
    if (any(type(v) is not int or v < 0 for v in (
        asset.active_saved_count, asset.host_id, asset.listings, asset.collections,
        asset.profile_emoji_refs, asset.wallet_layout_refs, asset.public_link_edits,
        asset.live_message_projections, asset.pending_offers, asset.unsettled_offer_funds,
        asset.withdrawal_records,
    )) or not isinstance(asset.owner_address, str) or not isinstance(asset.gift_address, str)):
        blockers.append("invalid_dependency_value")
    if asset.source != "flygram_internal":
        blockers.append("unproven_internal_provenance")
    if asset.unique_state != "unburned":
        blockers.append("unique_not_live")
    if asset.saved_lifecycle != "active" or asset.active_saved_count != 1:
        blockers.append("ambiguous_or_inactive_saved_gift")
    if asset.owner_address != "" or asset.gift_address != "" or asset.host_id != 0:
        blockers.append("wallet_or_on_chain_dependency")
    if asset.pending_offers != 0 or asset.unsettled_offer_funds != 0:
        blockers.append("unresolved_market_obligation")
    if asset.withdrawal_records != 0:
        blockers.append("withdrawal_dependency")
    if identity.owner_type == "channel":
        blockers.append("channel_projection_unproven")
    return tuple(blockers)


def _index(rows, key, label):
    result = {}
    for row in rows:
        idx = key(row)
        if type(idx) is not int or idx <= 0 or idx in result:
            raise ValueError(f"duplicate or invalid {label} ID")
        result[idx] = row
    return result


def review(expected: tuple[ExpectedGift, ...], observed: tuple[GiftSnapshot, ...]) -> dict:
    """Require exact scope and owner/active-row identity; return a reproducible review."""
    if not expected:
        raise ValueError("empty approved scope")
    want = _index(expected, lambda row: row.unique_id, "scope")
    have = _index(observed, lambda row: row.identity.unique_id, "observation")
    if set(want) != set(have):
        raise ValueError("observed IDs do not exactly match the confirmed scope")
    if len({row.saved_id for row in expected}) != len(expected):
        raise ValueError("saved identity is not unique")
    observed_json = []
    rejected = []
    eligible = []
    for uid in sorted(want):
        asset = have[uid]
        if not _valid_identity(want[uid]) or asset.identity != want[uid]:
            raise ValueError(f"identity drift for unique_id {uid}")
        found = classify(asset)
        if found:
            rejected.append((uid, found))
        else:
            eligible.append(uid)
        observed_json.append(asdict(asset))
    payload = dumps({"schema": 1, "items": observed_json}, sort_keys=True,
                    separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    digest = sha256(payload.encode("ascii")).hexdigest()
    return {"manifest_sha256": digest, "eligible_for_fixture": tuple(eligible),
            "blocked": tuple(rejected), "ready_for_isolated_fixture": not rejected}


def confirm_isolated_fixture(report: dict, typed_confirmation: str, fresh_report: dict) -> bool:
    """Only confirms the next synthetic exercise; intentionally cannot authorize writes."""
    before = report.get("manifest_sha256")
    after = fresh_report.get("manifest_sha256")
    if (report.get("ready_for_isolated_fixture") is not True
            or fresh_report.get("ready_for_isolated_fixture") is not True
            or type(before) is not str or type(after) is not str
            or len(before) != 64 or len(after) != 64):
        return False
    return compare_digest(before, after) and typed_confirmation == "REVIEW NFT FIXTURE " + before
