"""Check a dated acquisition claim against excerpts from one buyer's filings."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum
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
_LEGAL_SUFFIX = r"(?:,? (?:Inc|Corp|LLC|Ltd|Limited|Corporation|Incorporated)\.?)?"
_SHARES = r"(?:(?:all |the |remaining |outstanding )*(?:shares|stock|interests) (?:of|in) )?"
Verdict = Literal["yes", "no", "unknown"]


class BuyerCheck(Enum):
    """Earlier checks remain available for replaying published comparisons."""

    CLAUSE = "clause"
    SELLER = "seller"
    PAYMENT = "payment"
    TRANSFER = "transfer"
    OWNERSHIP = "ownership"
    SCOPE = "scope"
    TRANSACTION = "transaction"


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
    asset = rf"{_SHARES}{re.escape(target)}{_LEGAL_SUFFIX}"
    verb = rf"(?:acquired|bought|purchased)(?: {asset})?"
    transfer = rf"\b(?:{verb}|(?:acquisition|purchase) of {asset})"
    party = r"(?-i:[A-Z0-9][\w&'\u2019.,-]*|&|of|the|and)"
    agent = rf"(?: by (?:us|the company|{party}(?: {party})*))?"
    seller = rf"(?:{re.escape(buyer)}{_LEGAL_SUFFIX}|the company|us)"
    # A longer name (Summit Energy) need not refer to the issuer (Summit).
    end = r"(?=$|[.,;:()]| (?:by|for|on|in|at|as|under|pursuant to|all|the|was|closed)\b)"
    return bool(re.search(rf"{transfer}{agent},? (?:directly )?from {seller}{end}", masked, re.I))


def _payment_recipient_only(masked: str, target: str, buyer: str) -> bool:
    """A receipt can accompany a purchase. Require a separate link to the purchase."""
    if not re.search(r"\b(?:received|collected|paid|remitted|payment|proceeds)\b", masked, re.I):
        return False
    issuer = rf"(?:the company|{re.escape(buyer)}{_LEGAL_SUFFIX})"
    # A name at the end of a longer subject (North Summit) cannot identify Summit.
    start = r"(?:^|, |\b(?:when|after|as|once|while|and|that date) )"
    subject = rf"{start}(?:we|{issuer})"
    end = r"(?=$|[.,;:]| (?:when|after|as|for|on|at|in|by|and|was|the)\b| [$£€\d])"
    recipient = rf"(?:us|{issuer}){end}"
    amount = r"[$£€]?\d[\d,.]*(?: (?:million|billion|thousand))?"
    cash = (
        rf"(?:{amount}|payments?|proceeds|consideration|purchase price|cash|funds"
        r"|rebate|refund|financing|loan)"
    )
    received = rf"(?:received|collected) (?:a |the |full |net |gross |total )*{cash}"
    receipt = rf"{subject} (?:{received}|(?:was|were) paid\b)"
    payment = rf"\b(?:paid|received by|(?:payment|proceeds|paid|remitted|{amount}) to) {recipient}"
    payee = re.search(rf"{receipt}|{payment}", masked, re.I)
    if not payee:
        return False

    # A date on a later (or earlier) receipt cannot date the purchase itself.
    if masked.casefold().startswith(("on that date", "effective that date")):
        tail = masked[payee.end() :].casefold()
        split = re.search(r"\b(?:after|before|following)\b", tail)
        if split and _COMPLETED.search(tail, split.end()):
            return True

    asset = rf"(?:all of )?{_SHARES}{re.escape(target)}(?!\w){_LEGAL_SUFFIX}"
    verb = r"(?:bought|acquired|purchased)"
    deal = r"(?:acquisition|purchase) of"
    action = rf"(?:{verb}|(?:completed|closed|consummated) (?:its |our |the )?{deal}) {asset}"
    # A refund or loan can go to the buyer, including with a shared subject.
    detail = r"(?: (?:in )?(?:cash|financing|refund|rebate|proceeds|full))?"
    shared = rf"{receipt}{detail} (?:and|when it|after it)"
    active = rf"(?:{subject}|{shared}) {action}"
    passive = rf"(?:{asset} (?:was|were) {verb}|{deal} {asset}) by {recipient}"
    return not re.search(rf"{active}|{passive}", masked, re.I)


# Only whole-company transfers qualify. Bare "shares of" has no quantity.
_WHOLE = (
    r"(?:all (?:of )?(?:the )?(?:(?:issued and )?outstanding )?"
    r"(?:shares|stock|share capital|interests) (?:of|in) |every share of |100% of )"
)
_BUSINESS = rf"(?:{_WHOLE})?TargetCo{_LEGAL_SUFFIX}"
_BUYER = rf"(?:BuyerCo{_LEGAL_SUFFIX}|the company)"
_OTHER_PARTY = (
    r"(?!BuyerCo\b|TargetCo\b|the company\b|we\b|us\b)"
    r"(?:the seller|(?-i:[A-Z0-9][\w.,'&-]*(?: (?:[A-Z0-9][\w.,'&-]*|&|of))*))"
)
_PURCHASE = r"(?:acquired|bought|purchased)"
_TRANSFER = re.compile(
    rf"(?:we|{_BUYER}) (?:{_PURCHASE}|took ownership of) {_BUSINESS}(?: from {_OTHER_PARTY})?"
    rf"|{_BUSINESS} (?:was|were) {_PURCHASE}(?: from {_OTHER_PARTY})? by (?:us|{_BUYER})"
    rf"|(?:ownership of TargetCo|{_WHOLE}TargetCo) (?:was|were) (?:transferred|conveyed)"
    rf" to (?:purchaser )?(?:us|{_BUYER})"
    rf"|the (?:acquisition|purchase) of {_BUSINESS} by (?:us|{_BUYER}) (?:closed|was completed)",
    re.I,
)
_SALE = re.compile(
    rf"(?:{_OTHER_PARTY} sold {_BUSINESS}|{_BUSINESS} (?:was|were) sold(?: by {_OTHER_PARTY})?)"
    rf" to (?:us|{_BUYER})",
    re.I,
)
_PAYMENT_VERB = r"(?:paid|wired|remitted|reimbursed|disbursed|received|collected|released)"
_PAYMENT_ACTION = re.compile(
    rf"(?:(?:(?:seller )?{_OTHER_PARTY}|we|{_BUYER}|"
    r"(?:the|its|our) (?:[\w-]+ )?(?:owner|company|seller|agent|shareholders?)|"
    r"(?:the )?(?:cash |final |purchase )?(?:price|proceeds|payment|cash|consideration|installment)"
    r") (?:was |were )?)?"
    rf"{_PAYMENT_VERB}\b",
    re.I,
)
_PRICE = r",? for (?:cash|[$£€]\d[\d,.]*(?: (?:million|billion))?(?: in cash)?)$"
_SEPARATE_TIMING = re.compile(
    r"\b(?:after|before|earlier|later|since|until|prior|following|deferred|delayed|"
    r"next|last|during|option|(?:19|20)\d{2}|" + "|".join(MONTHS) + r")\b",
    re.I,
)


def _payment_detail(text: str) -> bool:
    """Only set aside one payment clause, never another purchase or co-buyer."""
    return bool(_PAYMENT_ACTION.match(text)) and not re.search(
        r"\b(?:and|purchased|bought|acquired|sold|transferred|conveyed|closed)\b", text, re.I
    )


# Keep the quantity tied to the equity, e.g. "all shares of capital stock of X".
_FULL_EQUITY = re.compile(
    r"\b(?:all|100(?:%| percent)) (?:of )?(?:the )?(?:(?:issued and )?outstanding )?"
    r"(?:(?:common |capital )?(?:stock|shares)(?: of (?:common |capital )?stock)?|"
    r"(?:ownership|membership|equity)(?: interests?)?|equity securities|share capital) "
    r"(?:of|in) TargetCo\b",
    re.I,
)
_TARGET_DESCRIPTION = re.compile(
    rf"\bTargetCo{_LEGAL_SUFFIX}(?: plc)?(?: \([“\"][\w& .'-]+[”\"]\))?"
    r"(?:, an? (?:[\w-]+ ){0,3}(?:corporation|company)(?: \([“\"][\w& .'-]+[”\"]\))?)?",
    re.I,
)

_PURCHASE_OBJECT = re.compile(rf"\b{_PURCHASE} ([\w -]+?) (?:of|in) TargetCo\b", re.I)
_NOMINAL_OBJECT = re.compile(r"\b(?:acquisition|purchase) of ([\w -]+?) (?:of|in) TargetCo\b", re.I)
_PASSIVE_OBJECT = re.compile(
    rf"\b([\w -]+?) (?:of|in) TargetCo{_LEGAL_SUFFIX} (?:was|were) {_PURCHASE}\b", re.I
)
_OWNERSHIP = re.compile(
    r"\b(?:stock|shares?|equity(?: securities)?|interests?|share capital|control|"
    r"ownership|investment|all|percent)$",
    re.I,
)
_BUSINESS_OBJECT = re.compile(
    r"\b(?:business|operations|(?:membership|equity) units|"
    r"(?:substantially )?all (?:of )?(?:the )?(?:"
    r"(?:business and )?(?:operating )?assets(?: and liabilities)?|"
    r"(?:outstanding )?(?:shares|stock|equity) and [\w -]+))$",
    re.I,
)
_LIMITED_RIGHT = re.compile(
    rf"\b(?:{_PURCHASE}|(?:acquisition|purchase) of) (?:(?!TargetCo\b)[\w-]+ ){{0,4}}"
    r"(?:(?:options?|warrants?|liens?|security interests?|licen[cs]es?) (?:to|on|over|for|in)|"
    r"rights? to (?:acquire|purchase|buy)) "
    rf"(?:(?!\b{_PURCHASE}\b)[^,;.])*?\bTargetCo\b",
    re.I,
)
_COLLATERAL = re.compile(
    r"\b(?:TargetCo (?:was|were) (?:pledged|posted as collateral)|"
    rf"pledged (?:(?!\b{_PURCHASE}\b)[^,;.])*?\bTargetCo)\b",
    re.I,
)
_PAYMENT_EVENT = re.compile(
    rf"\b(?:{_PAYMENT_VERB}|settled|made (?:\w+ ){{0,3}}(?:payment|installment)|"
    r"(?:payment|installment) was made)\b",
    re.I,
)


def _dates_payment(text: str) -> bool:
    """Reject a date attached to a separate payment for an earlier purchase."""
    before, _, after = text.partition("that date")
    if before.strip().casefold() in {"on", "effective"}:
        payment = _PAYMENT_EVENT.search(after)
        if not payment:
            return False
        tail = after[payment.end() :]
        return bool(
            re.search(
                rf"\b(?:after|following|previously|earlier|TargetCo, which)\b.*?\b{_PURCHASE}\b|"
                rf"\b{_PURCHASE} (?:earlier|previously|last|in \d{{4}})\b",
                tail,
                re.I,
            )
        )
    purchase = re.search(rf"\b(?:{_PURCHASE}|acquisition of)\b", before, re.I)
    if not purchase:
        return False
    payment = _PAYMENT_EVENT.search(before, purchase.end())
    if not payment:
        return False
    # An intervening price detail can precede an explicitly dated close.
    return not re.match(r"[^,]*, (?:was completed|closed) on $", before[payment.end() :], re.I)


_DEAL_NOUN = r"(?:acquisition|purchase|buyout) of"
_DEAL_ACTION = re.compile(rf"\b(?:{_PURCHASE}|{_DEAL_NOUN}) ", re.I)
_SOURCE = re.compile(
    r"\b(?:from|belonging to|(?:owned|held|operated|issued|leased|sold) by) $", re.I
)
_PURCHASE_RIGHT = re.compile(
    r"\b(?:rights? (?:of|over|on|to (?:bid|match|negotiate|make|acquire|buy|purchase))|"
    r"(?:pre[- ]?emptive|purchase) rights?)\b",
    re.I,
)
_DEAL_FINANCE = re.compile(
    rf"\b(?:payments?|installments?|funding|financing|settlement|loan|deposit) "
    rf"(?:for|on|of|towards?|in connection with) (?:the |its |our )?{_DEAL_NOUN} ",
    re.I,
)


def _indirect_target(text: str) -> bool:
    """Distinguish the object of a purchase from a company mentioned inside it."""
    lead, _, tail = text.partition("TargetCo")
    # A separate acquisition clause can still date a closing alongside financing.
    if _DEAL_FINANCE.search(lead):
        return not re.search(
            rf"\bwhich (?:was completed|closed) on that date\b|\b{_PURCHASE} {_BUSINESS}\b",
            tail,
            re.I,
        )

    # Use the nearest purchase predicate. In passive sentences its object comes first.
    if re.match(rf"{_LEGAL_SUFFIX} (?:was|were) {_PURCHASE}\b", tail, re.I):
        obj = lead.rpartition(", ")[2]
    else:
        parts = _DEAL_ACTION.split(lead)
        if len(parts) == 1:
            return False
        obj = parts[-1]
    if _PURCHASE_RIGHT.search(obj) and not _BUSINESS_OBJECT.search(obj.removesuffix(" of ")):
        return True
    source = _SOURCE.search(obj)
    if not source:
        return False
    # Shares issued by the target can convey ownership. Its debt cannot.
    return not (
        source[0].casefold() == "issued by " and _OWNERSHIP.search(obj[: source.start()].rstrip())
    )


def _other_asset_or_payment_date(masked: str, target: str, buyer: str, check: BuyerCheck) -> bool:
    """Check what was bought and which action the date modifies."""
    text = parse_input(masked, buyer, target)
    if text is None:
        return True
    if check is BuyerCheck.TRANSACTION and _indirect_target(text):
        return True
    obj = _PURCHASE_OBJECT.search(text)
    if check is not BuyerCheck.OWNERSHIP:
        if _LIMITED_RIGHT.search(text) or _COLLATERAL.search(text) or _dates_payment(text):
            return True
        if not obj:
            obj = _NOMINAL_OBJECT.search(text)
            # Filings can explicitly report an acquisition of assets as the deal.
            if obj and re.search(r"\bassets$", obj[1], re.I):
                return False
            obj = obj or _PASSIVE_OBJECT.search(text)
        if obj and _BUSINESS_OBJECT.search(obj[1]):
            return False
    # A quantity alone says nothing about ownership. Buying all the bonds
    # of a company is different from buying all its stock.
    if obj and "TargetCo" not in obj[1] and not _OWNERSHIP.search(obj[1]):
        return True
    if check is not BuyerCheck.OWNERSHIP:
        return False

    # Preserve the stricter ownership experiment for offline replay.
    if re.search(r"\b(?:TargetCo|interests? in TargetCo) was pledged\b", text, re.I):
        return True
    if re.search(
        rf"\b{_PURCHASE} (?:an? |the )?option (?:on|to|for) [^,;.]*?\bTargetCo\b", text, re.I
    ):
        return True
    if text.casefold().rstrip(".").endswith("on that date"):
        purchase = re.search(rf"\b{_PURCHASE} .*?\bTargetCo\b", text, re.I)
        if purchase:
            tail = text[purchase.end() :]
            links = re.finditer(r" (?:and|then|before) (?:later |then )?", tail, re.I)
            return any(_PAYMENT_ACTION.match(tail, link.end()) for link in links)
    return False


def _normalize_equity(text: str) -> str:
    """Simplify the object for matching only. Preserve the filing for the classifier."""
    text = _FULL_EQUITY.sub("all shares of TargetCo", text)
    text = _TARGET_DESCRIPTION.sub("TargetCo", text)
    text = re.sub(r"\b(?:around|approximately) (?=[$£€]\s*\d)", "", text, flags=re.I)
    return re.sub(r"(on that date,? and) (?:later|then) (?=paid\b)", r"\1 ", text, flags=re.I)


def _dated_transfer(masked: str, target: str, buyer: str, *, ownership: bool) -> bool:
    """Bind the date to an explicit transfer before admitting surrounding payment details."""
    text = parse_input(masked, buyer, target)
    if text is None:
        return False
    if ownership:
        text = _normalize_equity(text)
    if _ambiguous_date_or_scope(text if ownership else masked) or _SEPARATE_TIMING.search(text):
        return False
    text = text.rstrip(".")
    lead = re.match(
        r"(?:(?:on|effective) that date,?|at the that date closing,?|"
        r"the (?:deal|transaction) closed on that date when) ",
        text,
        re.I,
    )
    if lead:
        clause = text[lead.end() :]
    else:
        # A trailing date must follow the transfer, not a payment for it.
        date_match = re.search(r" (?:on|effective) that date\b", text, re.I)
        if not date_match:
            return False
        clause, tail = text[: date_match.start()], text[date_match.end() :]
        detail = re.fullmatch(r",? (?:and|with) (.+)", tail, re.I)
        if (
            tail
            and not re.fullmatch(_PRICE, tail, re.I)
            and not (detail and _payment_detail(detail[1]))
        ):
            return False

    prefix = re.match(r"(.+?) (?:when|and) (.+)", clause, re.I)
    if prefix and _payment_detail(prefix[1]):
        clause = prefix[2]
    if lead:
        tail_match = re.search(r",? (?:and|with) (.+)$", clause, re.I)
        if tail_match and _payment_detail(tail_match[1]):
            clause = clause[: tail_match.start()]
    clause = re.sub(_PRICE, "", clause, flags=re.I)
    if _SALE.fullmatch(clause):
        # Only this explicitly directed sale may pass the disposal veto.
        masked = re.sub(r"\bsold\b", "", masked, count=1, flags=re.I)
    elif not _TRANSFER.fullmatch(clause):
        return False
    return _eligible_closing(masked, target)


def _extract(
    source: Passage,
    target: str,
    date_only: bool,
    confirm_completion: Callable[[str], bool] | None,
    expanded: bool,
    scoped_buyer: str | None,
    parse: Parser | None,
    buyer_check: BuyerCheck,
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
        if scoped_buyer and buyer_check is not BuyerCheck.CLAUSE:
            if _buyer_is_seller(masked, target, scoped_buyer):
                return None
            if buyer_check is not BuyerCheck.SELLER and _payment_recipient_only(
                masked, target, scoped_buyer
            ):
                return None
            if buyer_check in (
                BuyerCheck.OWNERSHIP,
                BuyerCheck.SCOPE,
                BuyerCheck.TRANSACTION,
            ) and _other_asset_or_payment_date(masked, target, scoped_buyer, buyer_check):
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
        clause = None
    if confirm_completion is not None and expanded:
        if (
            clause is not None
            and _COMPLETED.search(clause)
            and re.search(rf"(?<!\w){re.escape(target)}(?!\w)", clause)
            and _eligible_closing(masked, target)
        ):
            return (event, "nli") if confirm_completion(masked) else None
        if (
            scoped_buyer
            and buyer_check
            in (BuyerCheck.TRANSFER, BuyerCheck.OWNERSHIP, BuyerCheck.SCOPE, BuyerCheck.TRANSACTION)
            and _dated_transfer(
                masked, target, scoped_buyer, ownership=buyer_check is BuyerCheck.OWNERSHIP
            )
        ):
            return (event, "transfer") if confirm_completion(masked) else None
        return None
    if clause is None:
        return None
    if confirm_completion is not None:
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
    expanded: bool = False,
    scoped_buyer: str | None = None,
    parse: Parser | None = None,
    buyer_check: BuyerCheck = BuyerCheck.TRANSACTION,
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
            buyer_check,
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
