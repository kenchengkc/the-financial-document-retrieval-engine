"""Check a dated acquisition claim against excerpts from one buyer's filings."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")
MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
_DATE = re.compile(r"\b(" + "|".join(MONTHS) + r") (\d{1,2}), (\d{4})\b", re.IGNORECASE)
_UNRESOLVED = re.compile(
    r"\b(no|not|never|if|unless|may|might|could|would|will|should|pending|proposed|"
    r"plans?|planned|expects?|expected|intends?|intended|anticipated|denied|failed|"
    r"reported|said|disclosed|(?<!previously )announced)\b|n['\u2019]t\b"
)
_OTHER_EVENT = re.compile(
    r"\b(?:agreements?|signed|signing|negotiations?|minority|stake)\b"
    r"|(?<!\d)(?!100%)\d+(?:\.\d+)?%|\b\d+[-/]\d+[-/]\d+\b"
    r"|\bacquired (?:shares|stock) of\b|[!?;] "
)
Verdict = Literal["yes", "no", "unknown"]


@dataclass(frozen=True)
class Passage:
    text: str
    available_at: datetime
    accession: str | None

    def __post_init__(self) -> None:
        if self.available_at.utcoffset() is None:
            raise ValueError("Passage availability needs a timezone")


@dataclass(frozen=True)
class Decision:
    verdict: Verdict
    reason: str
    citation: str | None = None
    cue: str | None = None
    event_date: date | None = None


def _completion_cue(clause: str, target: str, *, date_first: bool) -> str | None:
    """Require a completed action tied to the target, not just a nearby date."""
    if _UNRESOLVED.search(clause):
        return None
    name = (
        rf"(?<!\w){re.escape(target)}(?![\w'\u2019])"
        r"(?! (?:common |preferred )?(?:stock|shares|assets|bonds)\b)"
    )
    shares = r"(?:(?:all (?:of )?(?:the )?(?:outstanding )?|(?:the )?remaining )shares of )?"
    acquired = rf"\bacquired {shares}{name}|{name} was acquired\b"
    closed = (
        r"\b(?:completed|consummated|closed(?: on)?) (?:the |its |our )?"
        rf"(?:previously announced )?(?:acquisition of |merger with ){shares}{name}"
        rf"|\bacquisition of {name}(?: by [\w &.,'-]+)? (?:was completed|closed)\b"
    )
    for cue, pattern in (("acquired", acquired), ("explicit close", closed)):
        if match := re.search(pattern, clause):
            if date_first:
                return None if re.search(r"[.;!?] ", clause[: match.start()]) else cue
            return cue if match.end() == len(clause) else None
    return None


def _extract(
    source: Passage,
    target: str,
    date_only: bool,
    confirm_completion: Callable[[str], bool] | None,
) -> tuple[date, str] | None:
    text = " ".join(source.text.casefold().split())
    dates = list(_DATE.finditer(text))
    if len(dates) != 1 or not re.search(rf"(?<!\w){re.escape(target)}(?!\w)", text):
        return None
    match = dates[0]
    month, day, year = match.groups()
    try:
        event = date(int(year), MONTHS.index(month.title()) + 1, int(day))
    except ValueError:
        return None
    if event > source.available_at.astimezone(EASTERN).date():
        return None
    if date_only:
        return event, "date only"
    # Restrict the rule to one event clause, dated at its start or end.
    before, after = text[: match.start()], text[match.end() :]
    date_first = before == "on "
    if date_first:
        clause = after.lstrip(", ")
    elif before.endswith(" on ") and not after.strip(". "):
        clause = before[:-4]
    else:
        return None
    if confirm_completion is not None:
        masked = _DATE.sub("that date", " ".join(source.text.split()))
        if (
            _UNRESOLVED.search(clause)
            or _OTHER_EVENT.search(clause)
            or re.search(r"\. [A-Z]", masked)
            or re.search(rf"\b{re.escape(target)}(?:['\u2019]s| (?:shares|stock|bonds))\b", clause)
        ):
            return None
        return (event, "nli") if confirm_completion(masked) else None
    cue = _completion_cue(clause, target, date_first=date_first)
    return (event, cue) if cue else None


def verify_acquisition(
    target: str,
    by: date,
    cutoff: datetime,
    passages: Iterable[Passage],
    *,
    date_only: bool = False,
    confirm_completion: Callable[[str], bool] | None = None,
) -> Decision:
    """Compare an inclusive event date with evidence available at an inclusive instant."""
    if cutoff.utcoffset() is None:
        raise ValueError("Evidence cutoff needs a timezone")
    if date_only and confirm_completion is not None:
        raise ValueError("The date-only baseline cannot use a completion classifier")
    target = " ".join(target.casefold().split())
    if not target:
        raise ValueError("Missing acquisition target")
    available = sorted(
        (p for p in passages if p.available_at <= cutoff),
        key=lambda p: p.available_at,
        reverse=True,
    )
    if not available:
        return Decision("unknown", "No selected passage was available at this cutoff.")
    matches = []
    for source in available:
        if found := _extract(source, target, date_only, confirm_completion):
            matches.append((*found, source.accession))
    if not matches:
        return Decision("unknown", "The rule found no clear closing date for this acquisition.")
    event, cue, citation = matches[0]
    if any(other != event for other, _, _ in matches):
        return Decision("unknown", "The available passages give different dates.")
    verdict: Verdict = "yes" if event <= by else "no"
    label = "date" if date_only else "closing date"
    if event == by:
        reason = f"The {label} in the passage matches the day you selected."
    else:
        relation = "before" if event < by else "after"
        written = f"{MONTHS[event.month - 1]} {event.day}, {event.year}"
        reason = f"The {label} was {written}, {relation} the selected day."
    return Decision(verdict, reason, citation, cue, event)
