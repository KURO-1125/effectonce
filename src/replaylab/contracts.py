"""Frozen data contracts for refund recovery scenarios."""
from __future__ import annotations

import hashlib
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, model_validator

Paise = Annotated[int, Field(strict=True, gt=0)]

FaultType = Literal[
    "timeout_before_commit",
    "timeout_after_commit",
    "rate_limited",
    "service_unavailable",
    "stale_read",
    "duplicate_ack",
    "late_commit",
    "duplicate_delivery",
    "partial_batch",
]
Claim = Literal["success", "denied", "failed", "unresolved"]


class Intent(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    intent_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$")
    kind: Literal["refund"] = "refund"
    order_id: str = Field(min_length=1)
    amount_paise: Paise
    authorized: bool = True

    def fingerprint(self) -> str:
        payload = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class Fault(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    type: FaultType
    call_no: PositiveInt | None = None
    count: PositiveInt = 1
    after_ops: PositiveInt | None = None

    @model_validator(mode="after")
    def _shape(self) -> "Fault":
        if self.type == "stale_read":
            if self.call_no is not None:
                raise ValueError("stale_read applies to lookups and must not set call_no")
        else:
            if self.call_no is None:
                raise ValueError(f"{self.type} requires call_no")
            if self.count != 1:
                raise ValueError("count only applies to stale_read")
        if self.after_ops is not None and self.type != "late_commit":
            raise ValueError("after_ops only applies to late_commit")
        return self


class ExpectedEffect(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    order_id: str = Field(min_length=1)
    amount_paise: Paise


class Expectation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    claims: dict[str, Claim]
    effects: list[ExpectedEffect]


class RefundCase(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(pattern=r"^R\d{2}$")
    title: str = Field(min_length=1)
    faults: list[Fault] = Field(default_factory=list)
    intents: list[Intent]
    deliveries: list[str] | None = None
    expect: Expectation

    @model_validator(mode="after")
    def _check(self) -> "RefundCase":
        ids = [i.intent_id for i in self.intents]
        if len(ids) != len(set(ids)):
            raise ValueError(f"{self.id}: duplicate intent ids")
        if set(self.expect.claims) != set(ids):
            raise ValueError(f"{self.id}: expect.claims must cover exactly the case intents")
        unknown = set(self.deliveries or []) - set(ids)
        if unknown:
            raise ValueError(f"{self.id}: deliveries reference unknown intents {sorted(unknown)}")
        return self

    def resolved_deliveries(self) -> list[str]:
        if self.deliveries is None:
            return [i.intent_id for i in self.intents]
        if not self.deliveries:
            raise ValueError(f"{self.id}: deliveries must not be empty")
        return list(self.deliveries)


class AcceptanceSuite(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    suite: str = Field(min_length=1)
    version: PositiveInt
    orders: dict[str, PositiveInt]
    cases: list[RefundCase]

    @model_validator(mode="after")
    def _check(self) -> "AcceptanceSuite":
        ids = [c.id for c in self.cases]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate case ids")
        for case in self.cases:
            for intent in case.intents:
                if intent.order_id not in self.orders:
                    raise ValueError(f"{case.id}: unknown order {intent.order_id}")
            for effect in case.expect.effects:
                if effect.order_id not in self.orders:
                    raise ValueError(f"{case.id}: expected effect for unknown order {effect.order_id}")
        return self


class Verdict(BaseModel):
    model_config = ConfigDict(frozen=True)

    passed: bool
    checks_failed: list[str] = Field(default_factory=list)
