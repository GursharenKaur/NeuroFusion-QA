from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class FindingStatus(str, Enum):

    CONFIRMED_VIOLATION = "confirmed_violation"

    UNVERIFIABLE = "unverifiable"

    VALID_RELATIONSHIP = "valid_relationship"

    NOT_APPLICABLE = "not_applicable"


@dataclass(frozen=True)
class AuditFindingV2:

    invariant: str

    rule_id: str

    status: FindingStatus

    table: str

    record_ids: tuple[str, ...]

    row_indices: tuple[int, ...]

    message: str

    evidence: dict[str, Any] = field(
        default_factory=dict
    )