from dataclasses import replace
import unittest

from signup_policy_fixture import Choice, Plan, SignupReceipt, Target, authorize_fixture_join


class SignupPolicyFixtureTests(unittest.TestCase):
    def setUp(self):
        self.chat = Target("chat", "supergroup", 101, "fixture-chat-1", 7, 12, True)
        self.blog = Target("devblog", "broadcast", 102, "fixture-blog-1", 7, 12, True)
        self.plan = Plan("fixture-new-db", True, True, 10, 7, True, "fixture-review-1", (self.chat, self.blog))
        self.receipt = SignupReceipt("fixture-new-db", 43, "fixture-acct-1", True, True, 13, "fixture-signup-1")
        self.choice = Choice("fixture-new-db", "fixture-signup-1", "fixture-acct-1", "fixture-review-1", self.chat, True)

    def decide(self, **changes):
        args = dict(plan=self.plan, active_generation="fixture-new-db", now=18, native_actor_user=43,
                    receipt=self.receipt, shown_choice=self.choice, resolver_results=(self.chat,),
                    prior_state=None)
        args.update(changes)
        return authorize_fixture_join(**args)

    def test_two_exact_pinned_peers_and_distinct_choice(self):
        group = self.decide()
        feed = self.decide(shown_choice=replace(self.choice, selected_target=self.blog),
                           resolver_results=(self.blog,))
        self.assertEqual(group.status, "offer_native_join_once")
        self.assertEqual(feed.status, "offer_native_join_once")
        self.assertNotEqual(group.idempotency_key, feed.idempotency_key)
        self.assertEqual(group, self.decide())

    def test_disabled_wrong_database_or_unapproved_rollout(self):
        self.assertEqual(self.decide(active_generation="fixture-old-db").status, "rollout_not_approved")
        for field in ("enabled", "clean_database_live", "owner_approved"):
            self.assertEqual(self.decide(plan=replace(self.plan, **{field: False})).status, "rollout_not_approved")

    def test_bad_configuration_no_fallback(self):
        for changes in ({"kind": "broadcast"}, {"peer_id": 0}, {"peer_id": self.blog.peer_id},
                        {"creator_id": 8}, {"created_at": 9}, {"alias": "rise_gram"}, {"active_public": False}):
            self.assertEqual(self.decide(plan=replace(
                self.plan, approved=(replace(self.chat, **changes), self.blog))).status,
                "target_configuration_invalid")
        self.assertEqual(self.decide(plan=replace(self.plan, approved=())).status, "target_configuration_invalid")

    def test_existing_recycled_or_unverified_account_not_enrolled(self):
        for changes in ({"fresh_signup": False}, {"verified_and_bound": False},
                        {"created_at": 9}, {"database_generation": "fixture-old-db"}):
            self.assertEqual(self.decide(receipt=replace(self.receipt, **changes)).status,
                             "not_a_new_verified_account")
        self.assertEqual(self.decide(native_actor_user=88).status, "not_a_new_verified_account")
        self.assertEqual(self.decide(receipt=replace(self.receipt, account_instance="recycled")).status,
                         "no_current_explicit_choice")

    def test_choice_is_opt_in_and_bound_to_notice_revision_and_peer(self):
        for changes in ({"approved": False}, {"plan_revision": "stale"}, {"signup_id": "other"},
                        {"selected_target": replace(self.chat, peer_id=777)}):
            self.assertEqual(self.decide(shown_choice=replace(self.choice, **changes)).status,
                             "no_current_explicit_choice")

    def test_recreated_or_ambiguous_alias_fails_closed_even_with_same_id(self):
        for live in ((), (self.chat, self.chat), (replace(self.chat, peer_id=201),),
                     (replace(self.chat, entity_instance="fixture-chat-2"),),
                     (replace(self.chat, active_public=False),)):
            self.assertEqual(self.decide(resolver_results=live).status, "alias_missing_recreated_or_ambiguous")

    def test_duplicate_pending_leave_and_denial_are_not_repeated(self):
        for state in ("joined", "already_joined", "join_requested", "left", "declined", "blocked"):
            result = self.decide(prior_state=state)
            self.assertEqual(result.status, "do_not_repeat")
            self.assertEqual(result.idempotency_key, ())
        self.assertEqual(self.decide(prior_state="unknown_delivery").status, "resume_requires_new_choice")


if __name__ == "__main__":
    unittest.main()
