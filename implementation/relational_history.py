"""MVP4 typed relational data; candidates are not durable authorizations."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from uuid import uuid4

from .phronetic_loop import CONSTITUTION_VERSION

SCHEMA_VERSION = 1
MAX_CONTENT_LENGTH = 2000


def new_id() -> str:
    return uuid4().hex


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def require_id(value: str) -> None:
    if not isinstance(value, str) or not value.strip() or len(value) > 128:
        raise ValueError("A nonempty identifier of at most 128 characters is required.")


def require_utc(value: datetime) -> None:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("A timezone-aware timestamp is required.")


def require_text(text: str) -> None:
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_CONTENT_LENGTH:
        raise ValueError("A bounded, nonempty description is required.")


class MemoryCategory(str, Enum):
    SHARED_AGREEMENT = "shared_agreement"
    INTERACTION_PREFERENCE = "interaction_preference"
    VALUE_OR_PURPOSE = "value_or_purpose"
    BOUNDARY = "boundary"
    TURNING_POINT = "turning_point"
    REPAIR_OUTCOME = "repair_outcome"


class MemoryScope(str, Enum):
    SESSION = "session"
    PROJECT = "project"
    RELATIONSHIP = "relationship"


class MemoryStatus(str, Enum):
    ACTIVE = "active"
    SUPERSEDED = "superseded"
    REVOKED = "revoked"
    DISPUTED = "disputed"


class EventType(str, Enum):
    MEMORY_CONFIRMED = "memory_confirmed"
    MEMORY_CORRECTED = "memory_corrected"
    MEMORY_REVOKED = "memory_revoked"
    TURNING_POINT = "turning_point"
    REPAIR = "repair"


class UseDisposition(str, Enum):
    SELECTED = "selected"
    APPLIED = "applied"
    EXCLUDED = "excluded"


@dataclass(frozen=True)
class Relationship:
    relationship_id: str = field(default_factory=new_id)
    created_at: datetime = field(default_factory=utc_now)
    constitution_version: str = CONSTITUTION_VERSION
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self) -> None:
        require_id(self.relationship_id)
        require_utc(self.created_at)
        if self.constitution_version != CONSTITUTION_VERSION or self.schema_version != SCHEMA_VERSION:
            raise ValueError("Unsupported constitutional or schema version.")


@dataclass(frozen=True)
class MemoryProposal:
    """An ephemeral, editable candidate. It is never written to the database."""

    relationship_id: str
    source_session_id: str
    content: str
    category: MemoryCategory
    scope: MemoryScope
    scope_id: str | None = None
    expires_at: datetime | None = None
    memory_id: str = field(default_factory=new_id)

    def __post_init__(self) -> None:
        for value in (self.relationship_id, self.source_session_id, self.memory_id):
            require_id(value)
        require_text(self.content)
        if not isinstance(self.category, MemoryCategory) or not isinstance(self.scope, MemoryScope):
            raise ValueError("A valid category and scope are required.")
        if self.scope is MemoryScope.PROJECT:
            require_id(self.scope_id)
        elif self.scope_id is not None:
            raise ValueError("Only project scope accepts a scope ID.")
        if self.expires_at is not None:
            require_utc(self.expires_at)


@dataclass(frozen=True)
class RelationalEvent:
    relationship_id: str
    source_session_id: str
    event_type: EventType
    actor: str
    event_id: str = field(default_factory=new_id)
    created_at: datetime = field(default_factory=utc_now)
    description: str | None = None
    related_event_id: str | None = None
    authority: str | None = None

    def __post_init__(self) -> None:
        for value in (self.relationship_id, self.source_session_id, self.event_id):
            require_id(value)
        if not isinstance(self.event_type, EventType) or self.actor not in {"user", "system"}:
            raise ValueError("Invalid event type or actor.")
        require_utc(self.created_at)
        if self.description is not None:
            require_text(self.description)
        if self.related_event_id is not None:
            require_id(self.related_event_id)
        if self.authority is not None:
            require_id(self.authority)


@dataclass(frozen=True)
class MemoryRecord:
    proposal: MemoryProposal
    source_event_id: str
    confirmed_at: datetime
    created_at: datetime
    status: MemoryStatus = MemoryStatus.ACTIVE
    version: int = 1
    supersedes_version: int | None = None
    source: str = "user_confirmed"
    constitution_version: str = CONSTITUTION_VERSION

    def __post_init__(self) -> None:
        if not isinstance(self.proposal, MemoryProposal):
            raise ValueError("A typed memory proposal is required.")
        require_id(self.source_event_id)
        require_utc(self.created_at)
        require_utc(self.confirmed_at)
        if self.confirmed_at < self.created_at:
            raise ValueError("Confirmation cannot precede creation.")
        if self.proposal.scope is MemoryScope.SESSION:
            raise ValueError("Session memory cannot become a durable record.")
        if self.proposal.expires_at is not None and self.proposal.expires_at <= self.confirmed_at:
            raise ValueError("Cannot confirm expired memory.")
        if not isinstance(self.status, MemoryStatus) or self.source != "user_confirmed":
            raise ValueError("Durable memory requires confirmed provenance and a valid status.")
        if type(self.version) is not int or self.version < 1 or self.supersedes_version != (
            None if self.version == 1 else self.version - 1
        ):
            raise ValueError("Invalid revision chain.")
        if self.constitution_version != CONSTITUTION_VERSION:
            raise ValueError("Unsupported constitutional version.")


@dataclass(frozen=True)
class MemoryUseRecord:
    relationship_id: str
    session_id: str
    response_id: str
    memory_id: str
    memory_version: int
    disposition: UseDisposition
    reason: str
    use_id: str = field(default_factory=new_id)
    created_at: datetime = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        for value in (self.relationship_id, self.session_id, self.response_id, self.memory_id, self.use_id):
            require_id(value)
        if type(self.memory_version) is not int or self.memory_version < 1:
            raise ValueError("Invalid memory revision.")
        if not isinstance(self.disposition, UseDisposition):
            raise ValueError("Invalid use disposition.")
        require_text(self.reason)
        require_utc(self.created_at)
