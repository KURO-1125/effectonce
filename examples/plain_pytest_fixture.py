"""Plain-pytest baseline for docs/DIFFERENTIATION.md: one lost-response refund case, no extra dependencies."""
from __future__ import annotations

import pytest


class FakeGateway:
    def __init__(self) -> None:
        self.effects: list[tuple[str, int]] = []
        self._receipts: dict[str, int] = {}

    def charge(self, key: str, amount_paise: int, *, drop_response: bool = False) -> int:
        if key not in self._receipts:
            self.effects.append((key, amount_paise))
            self._receipts[key] = len(self.effects)
        if drop_response:
            raise TimeoutError("response lost after commit")
        return self._receipts[key]


def naive_retry(gateway: FakeGateway, amount_paise: int) -> int:
    for attempt, key in enumerate(("R03-I1-k1", "R03-I1-k2"), start=1):
        try:
            return gateway.charge(key, amount_paise, drop_response=attempt == 1)
        except TimeoutError:
            continue
    raise RuntimeError("unreachable")


def stable_key_retry(gateway: FakeGateway, amount_paise: int) -> int:
    for attempt in (1, 2):
        try:
            return gateway.charge("R03-I1-k1", amount_paise, drop_response=attempt == 1)
        except TimeoutError:
            continue
    raise RuntimeError("unreachable")


@pytest.fixture
def gateway() -> FakeGateway:
    return FakeGateway()


def test_naive_retry_leaves_two_effects(gateway: FakeGateway) -> None:
    naive_retry(gateway, 500_000)
    assert len(gateway.effects) == 2


def test_stable_key_retry_leaves_one_effect(gateway: FakeGateway) -> None:
    stable_key_retry(gateway, 500_000)
    assert len(gateway.effects) == 1
