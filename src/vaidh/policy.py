"""Who may see and do what. Decisions use trusted actor context, never document text."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

VISIBILITY = ["public_research", "matter_shared", "team_internal", "lawyer_private"]  # least to most restricted

# Only a source at least as authoritative may supersede another through its own wording.
AUTHORITY = {
    "court_order": 3,
    "court_notice": 3,
    "legal_source": 3,
    "document": 2,
    "party_record": 2,
    "transcript": 2,
    "client_email": 1,
    "client_message": 1,
}


def authority(kind: str | None) -> int:
    return AUTHORITY.get(kind or "", 1)


def most_restricted(*levels: str) -> str:
    return max(levels, key=VISIBILITY.index)


class PolicyError(PermissionError):
    pass


@dataclass(frozen=True)
class Actor:
    actor_id: str
    org: str
    matters: tuple[str, ...]
    visibility: tuple[str, ...] = ("matter_shared", "team_internal", "lawyer_private")
    can_approve: bool = False
    can_execute: bool = True
    name: str = ""
    role: str = ""

    @classmethod
    def from_story(cls, c: dict) -> Actor:
        return cls(
            c["actor_id"],
            c["org"],
            tuple(c["allowed_matters"]),
            tuple(c["allowed_visibility"]),
            c["may_approve_story_sandbox_actions"],
            c["may_execute_approved_story_actions"],
            c["name"],
            c["role"],
        )

    def may_access(self, org: str | None, matter: str | None, visibility: str) -> bool:
        if visibility == "public_research":
            return True
        return org == self.org and matter in self.matters and visibility in self.visibility


def payload_hash(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reasons: list[str] = field(default_factory=list)
    approval_id: str | None = None
