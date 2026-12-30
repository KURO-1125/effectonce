"""Runs acceptance cases under each agent policy and grades committed effects and claims."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from .agents import GuardedAgent, NaiveAgent, StableKeyAgent
from .contracts import AcceptanceSuite, RefundCase, Verdict
from .guard import Guard
from .ledger import Ledger
from .provider import FakeProvider

POLICIES = ("naive", "same_key", "guard")


def default_suite_path() -> Path:
    local = Path.cwd() / "scenarios" / "acceptance.json"
    if local.exists():
        return local
    package = Path(__file__).resolve().parent
    bundled = package / "scenarios" / "acceptance.json"
    if bundled.is_file():
        return bundled
    # Editable installs use the same file that setuptools maps into the wheel.
    source = package.parent.parent / "scenarios" / "acceptance.json"
    if package.parent.name == "src" and source.is_file():
        return source
    raise FileNotFoundError("scenarios/acceptance.json not found; pass --suite")


def load_suite(path: str | Path | None = None) -> AcceptanceSuite:
    suite_path = Path(path) if path else default_suite_path()
    return AcceptanceSuite.model_validate_json(suite_path.read_text(encoding="utf-8"))


@dataclass(frozen=True)
class CaseResult:
    case_id: str
    title: str
    policy: str
    verdict: Verdict
    effects_actual: tuple[tuple[str, int], ...]
    effects_expected: tuple[tuple[str, int], ...]
    claims: dict[str, str]
    expected_claims: dict[str, str]
    provider_calls: int
    lookups: int
    callbacks: int

    @property
    def passed(self) -> bool:
        return self.verdict.passed

    @property
    def extra_effects(self) -> int:
        return sum((Counter(self.effects_actual) - Counter(self.effects_expected)).values())

    @property
    def missing_effects(self) -> int:
        return sum((Counter(self.effects_expected) - Counter(self.effects_actual)).values())


def build_agent(policy: str, provider, max_attempts: int):
    if policy == "naive":
        return NaiveAgent(provider, max_attempts)
    if policy == "same_key":
        return StableKeyAgent(provider, max_attempts)
    if policy == "guard":
        return GuardedAgent(Guard(provider, Ledger(":memory:"), max_calls=max_attempts))
    raise ValueError(f"unknown policy {policy!r}; choose from {POLICIES}")


def build_case_result(
    case: RefundCase, policy: str, provider: FakeProvider, claims: dict[str, str], callbacks: int
) -> CaseResult:
    actual = tuple((effect.order_id, effect.amount_paise) for effect in provider.effects)
    expected = tuple((effect.order_id, effect.amount_paise) for effect in case.expect.effects)

    failed_checks: list[str] = []
    if Counter(actual) != Counter(expected):
        failed_checks.append(f"effects actual={sorted(actual)} expected={sorted(expected)}")
    if claims != dict(case.expect.claims):
        failed_checks.append(f"claims actual={claims} expected={dict(case.expect.claims)}")

    return CaseResult(
        case_id=case.id,
        title=case.title,
        policy=policy,
        verdict=Verdict(passed=not failed_checks, checks_failed=failed_checks),
        effects_actual=actual,
        effects_expected=expected,
        claims=claims,
        expected_claims=dict(case.expect.claims),
        provider_calls=provider.calls,
        lookups=provider.lookups,
        callbacks=callbacks,
    )


def run_case(case: RefundCase, policy: str, orders: dict[str, int], max_attempts: int = 3) -> CaseResult:
    provider = FakeProvider(orders, case.faults)
    agent = build_agent(policy, provider, max_attempts)
    intents = {intent.intent_id: intent for intent in case.intents}

    claims: dict[str, str] = {}
    for intent_id in case.resolved_deliveries():
        outcome = agent.handle_intent(intents[intent_id])
        claims[intent_id] = outcome.claim
        for receipt in provider.take_pending_acks():
            agent.on_receipt(receipt)

    return build_case_result(case, policy, provider, claims, getattr(agent, "callbacks_received", 0))


def run_matrix(suite: AcceptanceSuite, policies: tuple[str, ...] = POLICIES, max_attempts: int = 3) -> list[CaseResult]:
    return [run_case(case, policy, suite.orders, max_attempts) for policy in policies for case in suite.cases]


def matrix_markdown(results: list[CaseResult]) -> str:
    policies = list(dict.fromkeys(r.policy for r in results))
    case_ids = list(dict.fromkeys(r.case_id for r in results))
    titles = {r.case_id: r.title for r in results}
    lookup = {(r.case_id, r.policy): r for r in results}

    lines = ["| Case | Fault scenario | " + " | ".join(policies) + " |", "|---|---|" + "---|" * len(policies)]
    for case_id in case_ids:
        cells = []
        for policy in policies:
            r = lookup[(case_id, policy)]
            mark = "PASS" if r.passed else "FAIL"
            cells.append(f"{mark} {len(r.effects_actual)}/{len(r.effects_expected)} eff")
        lines.append(f"| {case_id} | {titles[case_id]} | " + " | ".join(cells) + " |")
    lines.append("")

    lines.append("| Policy | Cases passed | Extra effects vs expected | Missing effects | Claim mismatches | Calls | Lookups |")
    lines.append("|---|---|---|---|---|---|---|")
    for policy in policies:
        rows = [lookup[(case_id, policy)] for case_id in case_ids]
        claim_mismatch = sum(1 for r in rows if r.claims != r.expected_claims)
        lines.append(
            f"| {policy} | {sum(r.passed for r in rows)}/{len(rows)} | {sum(r.extra_effects for r in rows)} | "
            f"{sum(r.missing_effects for r in rows)} | {claim_mismatch} | {sum(r.provider_calls for r in rows)} | "
            f"{sum(r.lookups for r in rows)} |"
        )
    return "\n".join(lines)
