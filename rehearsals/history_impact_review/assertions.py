import json
import sys
from pathlib import Path

good, stop = (json.loads(Path(p).read_text()) for p in sys.argv[1:])
assert good["scope"] == "exact_kept_alias_shape", good
assert good["alias_resolution_counts"] == {"chat": 1, "group": 1, "rise_gram": 1}
assert good["channels"]["kept_clear_review"] == {
    "kept_peers": 2, "other_peers": 0, "visible_non_genesis_rows": 4, "kept_active_memberships": 4
}
assert good["channels"]["other_close_review"]["other_peers"] == 1
assert good["channels"]["linked_or_special"]["other_peers"] == 2
assert good["channels"]["gift_dependency"]["other_peers"] == 1
assert good["channels"]["collectible_or_profile_dependency"]["other_peers"] == 1
assert good["channels"]["creator_missing_or_protected"]["other_peers"] == 1
assert good["private"] == {
    "dm_both_boxes_review": {"pairs": 1, "visible_mailbox_rows": 2},
    "saved_messages": {"pairs": 1, "visible_mailbox_rows": 1},
    "gift_dependency": {"pairs": 2, "visible_mailbox_rows": 3},
    "service_or_unknown": {"pairs": 1, "visible_mailbox_rows": 1},
    "scheduled_dependency": {"pairs": 1, "visible_mailbox_rows": 1},
}
assert stop["scope"] == "stop_alias_shape_mismatch" and stop["channels"] == {} and stop["private"] == {}
assert all(x["mode"] == "read_only_review_not_authorization" and x["write_authorized"] is False for x in (good, stop))
allow_keys = {"schema", "mode", "scope", "alias_resolution_counts", "channels", "private",
              "requires_separate_asset_and_link_review", "write_authorized"}
assert set(good) == set(stop) == allow_keys
print("PASS: safe alias scope, expected aggregate-only buckets, repeatable output, drift STOP")
