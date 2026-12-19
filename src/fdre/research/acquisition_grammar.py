"""Connect an acquisition to its participants and date using dependency arcs."""

from __future__ import annotations

import re
from collections.abc import Callable
from enum import StrEnum
from typing import NamedTuple


class Arc(NamedTuple):
    text: str
    dep: str
    head: int


Tree = tuple[Arc, ...]
Parser = Callable[[str], Tree]


class Relation(StrEnum):
    PURCHASE = "purchase"
    MERGER = "merger"
    OWNERSHIP = "ownership"
    REMAINDER = "remaining ownership"
    CONFLICT = "conflict"
    UNKNOWN = "unknown"


def parse_input(masked: str, buyer: str, target: str) -> str | None:
    """Collapse known party spans for parsing only. Keep their observed order."""
    if re.search(r"\b(?:BuyerCo|TargetCo)\b", masked, re.I):
        return None
    names = {buyer.casefold(): "BuyerCo", target.casefold(): "TargetCo"}
    if len(names) != 2:
        return None
    pattern = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    return re.sub(
        rf"(?<!\w)(?:{pattern})(?!\w)", lambda m: names[m[0].casefold()], masked, flags=re.I
    )


def analyze(tree: Tree, buyer_name: str = "") -> Relation:
    """Follow the masked date to its governor, then read that predicate's arguments."""
    words = [t.text.casefold() for t in tree]
    children: list[list[int]] = [[] for _ in tree]
    for i, token in enumerate(tree):
        if not 0 <= token.head < len(tree):
            raise ValueError("Invalid dependency head")
        if token.head != i:
            children[token.head].append(i)

    def dependents(head: int, *labels: str) -> list[int]:
        return [i for i in children[head] if tree[i].dep in labels]

    def buyer(i: int) -> bool:
        return words[i] in {"we", "us", "buyerco"} or (
            words[i] == "company" and i > 0 and words[i - 1] == "the"
        )

    def different_buyer(i: int) -> bool:
        # A short name may refer to the issuer. Leave that case to the old reader.
        if buyer(i) or buyer_name.casefold().startswith(words[i] + " "):
            return False
        initials = "".join(w[0] for w in buyer_name.split()).casefold()
        return not (
            tree[i].text.isupper()
            and len(words[i]) >= 2
            and words[i][0] == initials[:1]
            and words[i][-1] == initials[-1:]
            and all(c in initials for c in words[i])
        )

    def target(i: int) -> bool:
        if words[i] in {"which", "that"} and tree[event].dep == "relcl":
            i = tree[event].head
        if words[i].rstrip(".") in {"inc", "corp", "limited", "ltd", "llc", "gmbh"}:
            return any(words[j] == "targetco" for j in dependents(i, "compound", "nmod"))
        return words[i] == "targetco"

    def objects(head: int, *prepositions: str) -> list[int]:
        return [
            obj
            for prep in children[head]
            if words[prep] in prepositions
            for obj in dependents(prep, "pobj")
        ]

    dates = [i for i in range(1, len(tree)) if words[i - 1 : i + 1] == ["that", "date"]]
    if len(dates) != 1 or "targetco" not in words:
        return Relation.UNKNOWN
    link = tree[dates[0]].head
    if words[link] not in {"on", "effective"}:
        return Relation.UNKNOWN
    event = tree[link].head
    verb = words[event]
    closing = {"completed", "consummated", "closed"}
    purchases = {"bought", "acquired", "purchased"}
    if verb not in closing | purchases | {"assumed", "merged", "became"}:
        if tree[event].dep in {"ROOT", "conj"} and purchases.intersection(words):
            return Relation.CONFLICT
        return Relation.UNKNOWN

    subjects = dependents(event, "nsubj", "nsubjpass")
    if tree[event].dep == "conj" and not subjects:
        subjects = dependents(tree[event].head, "nsubj")
    if len(subjects) != 1:
        return Relation.UNKNOWN
    subject = subjects[0]
    if verb in closing:
        # "We completed the acquisition of X" and "The acquisition of X by us closed".
        for deal in [subject, *dependents(event, "dobj")]:
            if words[deal] not in {"acquisition", "purchase", "merger"}:
                continue
            parties = objects(deal, "of", "with")
            agents = objects(deal, "by") if deal == subject else [subject]
            if len(parties) == len(agents) == 1:
                if (
                    target(agents[0])
                    or buyer(parties[0])
                    or (target(parties[0]) and different_buyer(agents[0]))
                ):
                    return Relation.CONFLICT
                if buyer(agents[0]) and target(parties[0]):
                    return Relation.MERGER if words[deal] == "merger" else Relation.PURCHASE
        # A subsequent acquisition is not dated by the completion of another task.
        if any(words[i] in purchases for i in dependents(event, "conj")):
            return Relation.CONFLICT
        return Relation.UNKNOWN

    if verb == "merged":
        # In "with and into", the second preposition is a conjunct of the first.
        recipients = objects(event, "into")
        for i in children[event]:
            if words[i] == "with":
                recipients.extend(objects(i, "into"))
        if not recipients:
            return Relation.UNKNOWN
        if target(subject) and len(recipients) == 1 and buyer(recipients[0]):
            return Relation.MERGER
        return Relation.CONFLICT

    if verb == "became":
        for obj in dependents(event, "attr"):
            if words[obj] != "subsidiary" or not target(subject):
                continue
            owners = objects(obj, "of")
            wholly_owned = any(
                words[i] == "owned" and any(words[j] == "wholly" for j in children[i])
                for i in children[obj]
            )
            if wholly_owned and len(owners) == 1 and buyer(owners[0]):
                return Relation.OWNERSHIP
        return Relation.UNKNOWN

    if tree[subject].dep == "nsubjpass":
        agents = objects(event, "by")
        if not agents:
            return Relation.UNKNOWN
        if target(subject) and len(agents) == 1 and buyer(agents[0]):
            return Relation.PURCHASE
        return Relation.CONFLICT

    direct = dependents(event, "dobj")
    if not buyer(subject):
        linked = direct + [i for obj in direct for i in objects(obj, "of", "in")]
        if target(subject) or (different_buyer(subject) and any(target(i) for i in linked)):
            return Relation.CONFLICT
        return Relation.UNKNOWN
    if len(direct) != 1:
        return Relation.UNKNOWN
    obj = direct[0]
    if target(obj) and verb != "assumed":
        return Relation.PURCHASE
    if words[obj] in {"part", "portion", "fraction"}:
        return Relation.CONFLICT
    if words[obj] in {"percent", "%"}:
        amounts = [words[i] for i in dependents(obj, "nummod")]
        if amounts != ["100"] and "remaining" not in words:
            return Relation.CONFLICT
    if words[obj] in {"shares", "stock", "interest", "interests", "control"}:
        parties = objects(obj, "of", "in")
        if len(parties) != 1 or not target(parties[0]):
            return Relation.UNKNOWN
        modifiers = {words[i] for i in children[obj]}
        if modifiers & {"preferred", "nonvoting", "class", "temporary", "operational", "shared"}:
            return Relation.CONFLICT
        if words[obj] == "control":
            if (
                verb == "assumed"
                and tree[event].dep == "conj"
                and words[tree[event].head] in purchases
            ):
                return Relation.OWNERSHIP
            return Relation.UNKNOWN
        if modifiers & {"some", "a", "minority", "partial", "few", "certain"}:
            return Relation.CONFLICT
        if "common" in modifiers and "outstanding" not in modifiers:
            return Relation.CONFLICT
        if "remaining" not in modifiers and dependents(obj, "nummod"):
            return Relation.CONFLICT
        # A negation attached to "own" can describe the shares left to acquire.
        for clause in dependents(obj, "relcl"):
            owners = dependents(clause, "nsubj")
            if (
                words[clause] == "own"
                and dependents(clause, "neg")
                and len(owners) == 1
                and (buyer(owners[0]) or words[owners[0]] == "it")
                and modifiers & {"the", "all", "remaining"}
            ):
                return Relation.REMAINDER
        if modifiers & {"all", "remaining"}:
            return Relation.OWNERSHIP
    if any(words[i] == "targetco" for i in objects(event, "from")):
        return Relation.CONFLICT
    return Relation.UNKNOWN
