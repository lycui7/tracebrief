"""A small runbook indexed by observable HTTP outcomes."""

from dataclasses import dataclass
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Attempt(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    at_ms: int = Field(ge=0, description="Milliseconds since the first attempt")
    result: int | Literal["timeout"] = Field(description="HTTP status or timeout")

    @model_validator(mode="after")
    def valid_result(self) -> Self:
        if isinstance(self.result, int) and not 100 <= self.result <= 599:
            raise ValueError("Expected an HTTP status from 100 to 599")
        return self


class Trace(BaseModel):
    """One delivery ID. No headers, secrets, payloads or personal identifiers."""

    model_config = ConfigDict(extra="forbid")
    attempts: list[Attempt] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def ordered(self) -> Self:
        stamps = [a.at_ms for a in self.attempts]
        if stamps != sorted(set(stamps)):
            raise ValueError("Attempt times must be strictly increasing")
        return self


@dataclass(frozen=True)
class Card:
    title: str
    limit: str
    next_check: str


RUNBOOK = {
    "RB-01": Card(
        "A retry was acknowledged after a timeout",
        "The first attempt may also have reached the receiver. Duplicate processing is unconfirmed.",
        "Compare the receiver's idempotency records for both attempts before any replay.",
    ),
    "RB-02": Card(
        "The sender received HTTP 429",
        "The response alone does not identify the quota or its reset time.",
        "Check Retry-After and the receiver's documented rate limit.",
    ),
    "RB-03": Card(
        "The sender received HTTP 400 or 422",
        "A 400 or 422 does not identify the field at fault.",
        "Compare the request schema with the receiver's validation errors.",
    ),
    "RB-04": Card(
        "The sender saw a server error",
        "A 5xx does not establish which upstream component failed.",
        "Correlate the attempt time with receiver and gateway logs.",
    ),
    "RB-05": Card(
        "The sender timed out",
        "There is no acknowledgement for this attempt. Processing remains unknown.",
        "Check receiver logs and idempotency state before retrying.",
    ),
    "RB-06": Card(
        "All attempts were acknowledged",
        "HTTP success alone does not establish downstream completion.",
        "Check the receiver's processing records if the expected effect is missing.",
    ),
}


def retrieve(trace: Trace) -> dict[str, list[int]]:
    """Retrieve applicable cards and exact 1-based witnesses, in runbook priority order."""
    matches: dict[str, list[int]] = {}
    last_timeout = None
    successes = []
    for i, attempt in enumerate(trace.attempts, 1):
        status = attempt.result
        if status == "timeout":
            last_timeout = i
            matches.setdefault("RB-05", []).append(i)
        elif 200 <= status < 300:
            successes.append(i)
            if last_timeout is not None:
                matches.setdefault("RB-01", [last_timeout, i])
                last_timeout = None
        elif status == 429:
            matches.setdefault("RB-02", []).append(i)
        elif status in (400, 422):
            matches.setdefault("RB-03", []).append(i)
        elif status >= 500:
            matches.setdefault("RB-04", []).append(i)
    if len(successes) == len(trace.attempts):
        matches["RB-06"] = successes
    return {key: matches[key] for key in RUNBOOK if key in matches}


EXAMPLES = {
    "retry": [(0, "timeout"), (3200, 202)],
    "throttle": [(0, 429), (1000, 429)],
    "validation": [(0, 422)],
    "mixed": [(0, 503), (1500, 429)],
    "unknown": [(0, 409)],
}


def example(name: str) -> Trace:
    return Trace(attempts=[Attempt(at_ms=t, result=s) for t, s in EXAMPLES[name]])
