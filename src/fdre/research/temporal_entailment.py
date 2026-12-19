"""Check a dated acquisition claim against excerpts from one buyer's filings."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal
from zoneinfo import ZoneInfo

from fdre.research.acquisition_grammar import Parser, Relation, analyze, parse_input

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
_COMPLETED = re.compile(
    r"\b(?:acquired|bought|completed|consummated|closed|completion of|closing of .+ occurred)\b"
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


def _eligible_closing(masked: str, target: str) -> bool:
    """Check the entire sentence, including qualifications after the date."""
    # Initials and consecutive company suffixes do not end a sentence.
    boundaries = re.sub(r"\b[A-Z]\.(?=[A-Z]| [A-Z])|\bCo\.(?= (?:Inc|Ltd)\b)", "", masked)
    if re.search(r"\. [A-Z]", boundaries):
        return False
    text = masked.casefold()
    if _UNRESOLVED.search(text) or re.search(
        r"\b(?:agreed|intention to|sold|sale of|disposed|divested|divestiture)\b"
        r"|\bsubject to\b(?! (?:customary )?purchase price adjustments\b)",
        text,
    ):
        return False
    # Buying the remaining interest completes ownership. A partial stake does not.
    text = re.sub(
        r"\bremaining \d{1,2}(?:\.\d+)?% (?=(?:equity |ownership )?(?:interest|shares)\b)",
        "remaining ",
        text,
    )
    text = re.sub(
        r"\b(?:via|under|pursuant to) (?:a |the )?(?:share |stock )?purchase agreement\b(?! to\b)",
        "",
        text,
    )
    if _OTHER_EVENT.search(text):
        return False
    # A later possessive mention can refer to the acquired company's operations.
    name = re.escape(target)
    partial = r"(?:['\u2019]s| (?:shares|stock|bonds|assets))\b"
    return not re.search(rf"\b{name}{partial}", text) or bool(
        re.search(rf"\bacquisition of {name}\b(?!{partial})", text)
    )


def _ambiguous_date_or_scope(masked: str) -> bool:
    return masked.casefold().count("that date") != 1 or bool(
        re.search(
            r"\b(?:except|excluding|or|around|approximately|at (?:the )?(?:latest|earliest))\b",
            masked,
            re.I,
        )
    )


def _scoped_closing(masked: str, target: str, buyer: str) -> bool:
    """Admit a dated clause only when its subject and object identify the deal."""
    if _ambiguous_date_or_scope(masked):
        return False
    name = re.escape(target)
    actor = rf"(?:we|the company|{re.escape(buyer)})"
    dated = r"(?:on|effective) that date,? "
    purchase = r"(?:acquired|bought|purchased)"

    # A relative clause can carry its own date before the main sentence resumes.
    action = rf"(?:{actor} {purchase}|was {purchase} by {re.escape(buyer)})"
    relative = rf"{name}, (?:which|that) {action} on that date, "
    if re.match(relative, masked, re.I):
        return _eligible_closing(masked, target)

    # The heading supplies the full name. The sentence must repeat the same
    # transaction type and a whole-word prefix of that name, with no other party.
    heading = re.fullmatch(
        rf"(acquisition of|merger with) {name}(?:,? (?:Inc|Corp|Ltd))?[.:] "
        rf"{dated}{actor} (?:completed|closed|consummated) (?:the |its |our )?"
        r"(?:previously announced )?\1 ([\w &'-]+)\.?",
        masked,
        re.I,
    )
    if heading:
        short = heading[2].casefold()
        return len(short) >= 3 and (short == target or target.startswith(short + " "))

    # The surviving entity must be the buyer. A merger with a third party
    # or into the buyer's subsidiary does not establish this direction.
    company = r"(?-i:[A-Z0-9][\w.,'-]*(?: (?:[A-Z0-9][\w.,'-]*|&|and|of))*)"
    subject = rf'(?:{name}|{company} \([“"]{name}[”"]\))'
    merger = rf"{subject} (?:was )?merged (?:with and )?into {re.escape(buyer)}"
    prefix = r'(?:on|effective) that date(?: \(the [“"](?:closing|effective) date[”"]\))?,? '
    if re.fullmatch(rf"(?:{prefix}{merger}|{merger} on that date)\.?", masked, re.I):
        return _eligible_closing(masked, target)

    # Only exempt a negation that modifies *prior ownership* of the complete
    # remaining interest. Keep every other veto and the model's input intact.
    ownership = re.fullmatch(
        rf"{dated}{actor} {purchase} (?:all (?:of )?(?:the )?|the (?:remaining|outstanding) )"
        rf"(?:equity )?(?:shares|interests?|stock) (?:of|in) {name} "
        r"(?:(?:that|which) )?(?:we|it|the company) did (not) (?:already |previously )?own"
        rf"(?:,? and (?:{name}|it) (?:became|is now) (?:our |a )?wholly[- ]owned subsidiary)?\.?",
        masked,
        re.I,
    )
    if ownership:
        return _eligible_closing(masked[: ownership.start(1)] + masked[ownership.end(1) :], target)
    return False


def _buyer_is_seller(masked: str, target: str, buyer: str) -> bool:
    """Tie 'from' to the purchase, not to a phrase such as 'financing from'."""
    if " from " not in masked.casefold():
        return False
    suffix = r"(?:,? (?:Inc|Corp|LLC|Ltd|Limited|Corporation|Incorporated)\.?)?"
    shares = r"(?:(?:all |the |remaining |outstanding )*(?:shares|stock|interests) (?:of|in) )?"
    asset = rf"{shares}{re.escape(target)}{suffix}"
    verb = rf"(?:acquired|bought|purchased)(?: {asset})?"
    transfer = rf"\b(?:{verb}|(?:acquisition|purchase) of {asset})"
    party = r"(?-i:[A-Z0-9][\w&'\u2019.,-]*|&|of|the|and)"
    agent = rf"(?: by (?:us|the company|{party}(?: {party})*))?"
    seller = rf"(?:{re.escape(buyer)}{suffix}|the company|us)"
    # A longer name (Summit Energy) need not refer to the issuer (Summit).
    end = r"(?=$|[.,;:()]| (?:by|for|on|in|at|as|under|pursuant to|all|the|was|closed)\b)"
    return bool(re.search(rf"{transfer}{agent},? (?:directly )?from {seller}{end}", masked, re.I))


def _extract(
    source: Passage,
    target: str,
    date_only: bool,
    confirm_completion: Callable[[str], bool] | None,
    expanded: bool,
    scoped_buyer: str | None,
    parse: Parser | None,
    check_seller: bool,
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
    if confirm_completion is not None:
        masked = _DATE.sub("that date", " ".join(source.text.split()))
        if scoped_buyer and check_seller and _buyer_is_seller(masked, target, scoped_buyer):
            return None
        if scoped_buyer and parse is not None:
            # Approximate prices do not qualify the closing date.
            scope = re.sub(r"\b(?:around|approximately) (?=[$£€]\s*\d)", "", masked, flags=re.I)
            if _ambiguous_date_or_scope(scope):
                return None
            sentence = parse_input(masked, scoped_buyer, target)
            if sentence is None:
                return None
            relation = analyze(parse(sentence), scoped_buyer)
            if relation is Relation.CONFLICT:
                return None
            eligibility = masked
            if relation is Relation.REMAINDER:
                eligibility = re.sub(
                    r"\bnot (?=(?:already |previously )?own\b)", "", masked, count=1, flags=re.I
                )
            if relation is not Relation.UNKNOWN and _eligible_closing(eligibility, target):
                return (event, relation.value) if confirm_completion(masked) else None
        if scoped_buyer and _scoped_closing(masked, target, scoped_buyer):
            return (event, "nli") if confirm_completion(masked) else None
    # Restrict the rule to one event clause, dated at its start or end.
    before, after = text[: match.start()], text[match.end() :]
    date_first = before == "on " or (expanded and before == "effective ")
    if date_first:
        clause = after.lstrip(", ")
    elif before.endswith(" on ") and (
        not after.strip(". ") or (expanded and after.startswith((", for ", " and contributed ")))
    ):
        clause = before[:-4]
    else:
        return None
    if confirm_completion is not None:
        if expanded:
            if (
                not _COMPLETED.search(clause)
                or not re.search(rf"(?<!\w){re.escape(target)}(?!\w)", clause)
                or not _eligible_closing(masked, target)
            ):
                return None
        elif (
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
    expanded: bool = False,
    scoped_buyer: str | None = None,
    parse: Parser | None = None,
    check_seller: bool = True,
) -> Decision:
    """Compare an inclusive event date with evidence available at an inclusive instant."""
    if cutoff.utcoffset() is None:
        raise ValueError("Evidence cutoff needs a timezone")
    if parse is not None and scoped_buyer is None:
        raise ValueError("Grammar requires a buyer")
    if scoped_buyer is not None:
        scoped_buyer = " ".join(scoped_buyer.split())
        if not scoped_buyer:
            raise ValueError("Missing acquisition buyer")
        expanded = True
    if expanded and confirm_completion is None:
        raise ValueError("Expanded recognition requires a completion classifier")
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
        if found := _extract(
            source,
            target,
            date_only,
            confirm_completion,
            expanded,
            scoped_buyer,
            parse,
            check_seller,
        ):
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
