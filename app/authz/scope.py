import uuid
from dataclasses import dataclass
from enum import Enum


class ScopeKind(str, Enum):
    all = "all"
    one = "one"
    none = "none"


@dataclass(frozen=True)
class CompanyScope:
    """Which companies a list may show. Replaces company_id=None, which meant "every company" for
    an admin and "no company" for a manager without one (bugs.md #39)."""

    kind: ScopeKind
    company_id: uuid.UUID | None = None
    include_ownerless: bool = False  # products with no owning company belong to the platform

    @classmethod
    def all_companies(cls) -> "CompanyScope":
        return cls(ScopeKind.all, None, include_ownerless=True)

    @classmethod
    def only(cls, company_id: uuid.UUID, include_ownerless: bool) -> "CompanyScope":
        return cls(ScopeKind.one, company_id, include_ownerless)

    @classmethod
    def nothing(cls) -> "CompanyScope":
        return cls(ScopeKind.none)

    def allows(self, company_id: uuid.UUID | None) -> bool:
        if self.kind == ScopeKind.all:
            return True
        if self.kind == ScopeKind.none:
            return False
        return company_id == self.company_id or (company_id is None and self.include_ownerless)
