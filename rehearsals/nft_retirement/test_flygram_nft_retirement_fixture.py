import unittest
from dataclasses import replace
from flygram_nft_retirement_fixture import (
    ExpectedGift, GiftSnapshot, classify, confirm_isolated_fixture, review,
)


class RetirementFixtureTests(unittest.TestCase):
    def setUp(self):
        self.expected = ExpectedGift(101, "user", 5, 201)
        self.gift = GiftSnapshot(
            identity=self.expected, source="flygram_internal", unique_state="unburned",
            saved_lifecycle="active", active_saved_count=1, owner_address="", gift_address="",
            host_id=0, listings=1, collections=2, profile_emoji_refs=1,
            wallet_layout_refs=1, public_link_edits=1, live_message_projections=3,
            pending_offers=0, unsettled_offer_funds=0, withdrawal_records=0,
            dependency_read_complete=True, dependency_fingerprint="a" * 64,
        )

    def reviewed(self, gift=None):
        return review((self.expected,), (gift or self.gift,))

    def test_live_internal_gift_is_only_fixture_eligible(self):
        result = self.reviewed()
        self.assertEqual(result["eligible_for_fixture"], (101,))
        self.assertTrue(result["ready_for_isolated_fixture"])

    def test_every_blocker_fails_closed(self):
        cases = (
            ({"source": "unknown"}, "unproven_internal_provenance"),
            ({"unique_state": "burned"}, "unique_not_live"),
            ({"saved_lifecycle": "exported"}, "ambiguous_or_inactive_saved_gift"),
            ({"active_saved_count": 2}, "ambiguous_or_inactive_saved_gift"),
            ({"owner_address": "fixture-wallet"}, "wallet_or_on_chain_dependency"),
            ({"gift_address": "fixture-nft"}, "wallet_or_on_chain_dependency"),
            ({"host_id": 19}, "wallet_or_on_chain_dependency"),
            ({"pending_offers": 1}, "unresolved_market_obligation"),
            ({"unsettled_offer_funds": 1}, "unresolved_market_obligation"),
            ({"withdrawal_records": 1}, "withdrawal_dependency"),
            ({"dependency_read_complete": False}, "incomplete_dependencies"),
            ({"dependency_fingerprint": "g" * 64}, "incomplete_dependencies"),
            ({"pending_offers": True}, "invalid_dependency_value"),
            ({"live_message_projections": -1}, "invalid_dependency_value"),
        )
        for attrs, reason in cases:
            with self.subTest(attrs=attrs):
                result = self.reviewed(replace(self.gift, **attrs))
                self.assertFalse(result["ready_for_isolated_fixture"])
                self.assertIn(reason, result["blocked"][0][1])

    def test_channel_projections_are_not_supported(self):
        asset = replace(self.gift, identity=replace(self.expected, owner_type="channel"))
        self.assertIn("channel_projection_unproven", classify(asset))

    def test_owner_saved_id_and_scope_drift_are_rejected(self):
        for field, changed in (("owner_id", 8), ("saved_id", 208), ("unique_id", 108)):
            changed_asset = replace(self.gift, identity=replace(self.expected, **{field: changed}))
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.reviewed(changed_asset)
        with self.assertRaises(ValueError):
            review((self.expected,), (self.gift, self.gift))
        with self.assertRaises(ValueError):
            review((self.expected,), ())
        with self.assertRaises(ValueError):
            review((), ())

    def test_active_listing_changes_manifest_and_invalidates_review(self):
        before = self.reviewed()
        fresh = self.reviewed(replace(self.gift, listings=0))
        phrase = "REVIEW NFT FIXTURE " + before["manifest_sha256"]
        self.assertTrue(confirm_isolated_fixture(before, phrase, before))
        self.assertFalse(confirm_isolated_fixture(before, phrase, fresh))
        same_count = self.reviewed(replace(self.gift, dependency_fingerprint="b" * 64))
        self.assertFalse(confirm_isolated_fixture(before, phrase, same_count))
        self.assertFalse(confirm_isolated_fixture(before, "yes", before))

    def test_input_order_does_not_change_manifest(self):
        expected2 = ExpectedGift(102, "user", 9, 202)
        gift2 = replace(self.gift, identity=expected2)
        a = review((self.expected, expected2), (self.gift, gift2))
        b = review((expected2, self.expected), (gift2, self.gift))
        self.assertEqual(a, b)
        blocked = review((self.expected, expected2), (self.gift, replace(gift2, pending_offers=1)))
        self.assertFalse(blocked["ready_for_isolated_fixture"])
        self.assertEqual(blocked["eligible_for_fixture"], (101,))


if __name__ == "__main__":
    unittest.main()
