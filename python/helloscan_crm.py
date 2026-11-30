"""HelloScan Step 6 CRM matching and consent core.

The score is a deterministic similarity score, NOT a calibrated probability.
This module never connects to or writes to the CRM database.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher
from enum import Enum
import re
from typing import Any, Iterable
from urllib.parse import urlparse

EXACT_MATCH_THRESHOLD = 0.99
LEGAL_SUFFIXES = {
    "limited", "ltd", "inc", "incorporated", "llc", "plc", "corp",
    "corporation", "company", "co", "gmbh", "llp", "pte", "private",
}


def normalize_name(value: str | None) -> str:
    value = (value or "").casefold().replace("&", " and ")
    tokens = re.findall(r"[a-z0-9]+", value)
    while tokens and tokens[-1] in LEGAL_SUFFIXES:
        tokens.pop()
    return " ".join(tokens)


def normalize_tin(value: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (value or "").casefold())


def normalize_domain(value: str | None) -> str:
    value = (value or "").strip().casefold()
    if not value:
        return ""
    parsed = urlparse(value if "://" in value else f"https://{value}")
    return (parsed.hostname or "").removeprefix("www.")


@dataclass(frozen=True)
class ScannedCompany:
    legal_name: str = ""
    website: str = ""
    tin: str = ""


@dataclass(frozen=True)
class CrmCompany:
    """Joined view of crm_clients and available company-information rows."""
    client_id: str
    legal_name: str
    website: str = ""
    tin: str = ""
    inquiry_ids: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class CandidateMatch:
    client_id: str
    legal_name: str
    score: float
    is_exact_match: bool
    reasons: tuple[str, ...]
    conflicts: tuple[str, ...]
    inquiry_ids: tuple[str, ...]


@dataclass(frozen=True)
class MatchResult:
    exact_match: CandidateMatch | None
    closest_match: CandidateMatch | None
    candidates: tuple[CandidateMatch, ...]
    message: str


def _score(scanned: ScannedCompany, candidate: CrmCompany) -> CandidateMatch:
    scan_name, crm_name = normalize_name(scanned.legal_name), normalize_name(candidate.legal_name)
    scan_domain, crm_domain = normalize_domain(scanned.website), normalize_domain(candidate.website)
    scan_tin, crm_tin = normalize_tin(scanned.tin), normalize_tin(candidate.tin)

    name_ratio = SequenceMatcher(None, scan_name, crm_name).ratio() if scan_name and crm_name else 0.0
    name_exact = bool(scan_name and crm_name and scan_name == crm_name)
    domain_exact = bool(scan_domain and crm_domain and scan_domain == crm_domain)
    tin_exact = bool(scan_tin and crm_tin and scan_tin == crm_tin)
    tin_conflict = bool(scan_tin and crm_tin and scan_tin != crm_tin)
    domain_conflict = bool(scan_domain and crm_domain and scan_domain != crm_domain)

    parts: list[tuple[float, float]] = []
    if scan_name and crm_name:
        parts.append((name_ratio, 0.60))
    if scan_domain and crm_domain:
        parts.append((float(domain_exact), 0.25))
    if scan_tin and crm_tin:
        parts.append((float(tin_exact), 0.15))
    weight = sum(w for _, w in parts)
    score = sum(v * w for v, w in parts) / weight if weight else 0.0

    reasons, conflicts = [], []
    if name_exact:
        reasons.append("normalized legal company name matches")
    elif name_ratio:
        reasons.append(f"company-name similarity is {name_ratio:.1%}")
    if domain_exact:
        reasons.append("website domain matches")
    if tin_exact:
        reasons.append("TIN matches exactly")
    if tin_conflict:
        conflicts.append("TIN differs")
    if domain_conflict:
        conflicts.append("website domain differs")

    # Exact match requires strong independent evidence. Name-only matches
    # are never promoted to exact. Conflicting identifiers always block it.
    strong_tin = tin_exact and name_ratio >= 0.80 and not domain_conflict
    strong_name_domain = name_exact and domain_exact and not tin_conflict
    exact = (strong_tin or strong_name_domain) and not conflicts
    if exact:
        score = max(score, EXACT_MATCH_THRESHOLD)
    elif conflicts:
        score = min(score, 0.49)

    return CandidateMatch(
        candidate.client_id, candidate.legal_name, round(min(score, 1.0), 4),
        exact, tuple(reasons), tuple(conflicts), candidate.inquiry_ids,
    )


def find_matches(scanned: ScannedCompany, records: Iterable[CrmCompany]) -> MatchResult:
    ranked = tuple(sorted(
        (_score(scanned, record) for record in records),
        key=lambda item: (item.is_exact_match, item.score),
        reverse=True,
    ))
    exacts = [item for item in ranked if item.is_exact_match and item.score >= EXACT_MATCH_THRESHOLD]
    # More than one exact candidate is ambiguous and must not auto-select.
    exact = exacts[0] if len(exacts) == 1 else None
    closest = ranked[0] if ranked else None
    if exact:
        message = "An exact company match was found. User confirmation is required."
    elif closest:
        message = "No exact match found. The closest existing record is shown for review."
    else:
        message = "No matching CRM records found. Search manually or request a new record."
    return MatchResult(exact, closest, ranked, message)


class UserChoice(str, Enum):
    USE_EXISTING = "use_existing"
    CREATE_NEW = "create_new"
    MANUAL_SEARCH = "manual_search"
    CANCEL = "cancel"


class ConsentRequiredError(RuntimeError):
    pass


@dataclass(frozen=True)
class PendingAction:
    choice: UserChoice
    client_id: str | None = None
    inquiry_id: str | None = None
    payload: dict[str, Any] | None = None
    summary: str = ""


@dataclass(frozen=True)
class AuditDecision:
    choice: UserChoice
    confirmed: bool
    client_id: str | None
    inquiry_id: str | None
    summary: str


def prepare_action(
    choice: UserChoice, *, client_id: str | None = None,
    inquiry_id: str | None = None, payload: dict[str, Any] | None = None,
) -> PendingAction:
    """Prepare a proposal only; this function performs no database writes."""
    if choice == UserChoice.USE_EXISTING and not client_id:
        raise ValueError("Selecting an existing client requires client_id")
    if choice == UserChoice.CREATE_NEW and not payload:
        raise ValueError("Creating a new client requires reviewed company/contact payload")
    if choice == UserChoice.MANUAL_SEARCH:
        return PendingAction(choice, summary="Open manual CRM search")
    if choice == UserChoice.CANCEL:
        return PendingAction(choice, summary="Cancel this scan workflow")
    if choice == UserChoice.USE_EXISTING:
        summary = f"Add reviewed contact to client {client_id}"
        summary += f" and inquiry {inquiry_id}" if inquiry_id else "; inquiry selection still required"
        return PendingAction(choice, client_id, inquiry_id, payload, summary)
    return PendingAction(choice, payload=payload, summary="Create a new client and inquiry using reviewed details")


def confirm_action(action: PendingAction, *, confirmed: bool) -> AuditDecision:
    """Record an explicit user decision. A declined prompt cannot authorize writes."""
    if not confirmed:
        return AuditDecision(UserChoice.CANCEL, False, action.client_id, action.inquiry_id,
                             "User declined or cancelled the proposed CRM action")
    if action.choice == UserChoice.USE_EXISTING and not action.inquiry_id:
        raise ConsentRequiredError("Select an inquiry before confirming the existing-client action")
    return AuditDecision(action.choice, True, action.client_id, action.inquiry_id, action.summary)


def authorize_write(decision: AuditDecision) -> dict[str, Any]:
    """Return a write intent only after explicit confirmation; never writes itself."""
    if not decision.confirmed:
        raise ConsentRequiredError("Explicit user confirmation is required")
    if decision.choice not in (UserChoice.USE_EXISTING, UserChoice.CREATE_NEW):
        raise ConsentRequiredError("This choice does not authorize a CRM write")
    if decision.choice == UserChoice.USE_EXISTING and (not decision.client_id or not decision.inquiry_id):
        raise ConsentRequiredError("Both an existing client and inquiry must be selected")
    return {
        "operation": decision.choice.value,
        "client_id": decision.client_id,
        "inquiry_id": decision.inquiry_id,
        "summary": decision.summary,
        "requires_reviewed_payload": decision.choice == UserChoice.CREATE_NEW,
    }
