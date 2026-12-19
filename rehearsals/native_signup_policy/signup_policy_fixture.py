"""Test-only policy for FlyGram's optional new-account suggestions.

No server imports, credentials, membership writer, network, or deploy hook.
All identities used by the test suite are fictitious and local.
"""
from dataclasses import dataclass

ALLOWED = {"chat": "supergroup", "devblog": "broadcast"}
TERMINAL_OR_PENDING = {"joined", "already_joined", "join_requested", "left", "declined", "blocked"}


@dataclass(frozen=True)
class Target:
    alias: str
    kind: str
    peer_id: int
    entity_instance: str
    creator_id: int
    created_at: int
    active_public: bool


@dataclass(frozen=True)
class Plan:
    database_generation: str
    clean_database_live: bool
    enabled: bool
    rollout_at: int
    owner_id: int
    owner_approved: bool
    revision: str
    approved: tuple[Target, ...]


@dataclass(frozen=True)
class SignupReceipt:
    database_generation: str
    user_id: int
    account_instance: str
    verified_and_bound: bool
    fresh_signup: bool
    created_at: int
    signup_id: str


@dataclass(frozen=True)
class Choice:
    database_generation: str
    signup_id: str
    account_instance: str
    plan_revision: str
    selected_target: Target
    approved: bool


@dataclass(frozen=True)
class Decision:
    status: str
    idempotency_key: tuple = ()


def authorize_fixture_join(
    plan: Plan, *, active_generation: str, now: int, native_actor_user: int,
    receipt: SignupReceipt, shown_choice: Choice, resolver_results: tuple[Target, ...],
    prior_state: str | None,
) -> Decision:
    if (not active_generation or plan.database_generation != active_generation
            or not plan.clean_database_live or not plan.enabled
            or not plan.owner_approved or not plan.revision or plan.owner_id <= 0
            or not (0 < plan.rollout_at <= now)):
        return Decision("rollout_not_approved")
    if (len(plan.approved) != len(ALLOWED)
            or {p.alias for p in plan.approved} != set(ALLOWED)
            or len({p.peer_id for p in plan.approved}) != len(ALLOWED)
            or len({p.entity_instance for p in plan.approved}) != len(ALLOWED)
            or any(p.kind != ALLOWED[p.alias] or p.creator_id != plan.owner_id
                   or p.peer_id <= 0 or not p.active_public or not p.entity_instance
                   or not (plan.rollout_at <= p.created_at <= now)
                   for p in plan.approved)):
        return Decision("target_configuration_invalid")
    if (receipt.database_generation != active_generation
            or not receipt.verified_and_bound or not receipt.fresh_signup
            or not receipt.account_instance or not receipt.signup_id
            or receipt.user_id != native_actor_user or receipt.user_id <= 0
            or not (plan.rollout_at <= receipt.created_at <= now)):
        return Decision("not_a_new_verified_account")
    target = shown_choice.selected_target
    if (not shown_choice.approved or shown_choice.database_generation != active_generation
            or shown_choice.signup_id != receipt.signup_id
            or shown_choice.account_instance != receipt.account_instance
            or shown_choice.plan_revision != plan.revision
            or target not in plan.approved):
        return Decision("no_current_explicit_choice")
    if resolver_results != (target,):
        return Decision("alias_missing_recreated_or_ambiguous")
    if prior_state in TERMINAL_OR_PENDING:
        return Decision("do_not_repeat")
    if prior_state is not None:
        return Decision("resume_requires_new_choice")
    return Decision("offer_native_join_once", (
        active_generation, receipt.account_instance, receipt.signup_id,
        target.alias, target.peer_id, target.entity_instance,
    ))
