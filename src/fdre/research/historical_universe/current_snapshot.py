"""Read and reconcile present-day constituents without inferring historical membership."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from fdre.research.historical_universe import SecurityIdentityRecord
from fdre.research.historical_universe.lineage import normalize_symbol


@dataclass(frozen=True, slots=True)
class CurrentSecuritySeed:
    symbol: str
    primary_ticker: str
    source: str
    source_observed_at: datetime
    snapshot_sha256: str


@dataclass(frozen=True, slots=True)
class CurrentSecurityBootstrapInput:
    source: str
    source_observed_at: datetime
    snapshot_sha256: str
    constituent_symbol_count: int
    seeds: tuple[CurrentSecuritySeed, ...]
    missing_catalog_symbols: tuple[str, ...]


def _parse_timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timestamp must include a timezone offset")
    return parsed


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Reject duplicate JSON keys before a conflicting alias can be overwritten."""
    fields: dict[str, object] = {}
    for key, value in pairs:
        if key in fields:
            raise ValueError(f"duplicate snapshot key {key!r}")
        fields[key] = value
    return fields


def load_current_security_bootstrap(path: Path) -> CurrentSecurityBootstrapInput:
    """Parse the committed current-constituent snapshot into deterministic security seeds."""

    raw = path.read_bytes()
    payload = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_fields)
    if not isinstance(payload, dict):
        raise ValueError("current constituent snapshot must be an object")
    aliases_raw = payload.get("aliases")
    primary_raw = payload.get("primary_tickers")
    missing_raw = payload.get("missing_from_catalog")
    source_raw = payload.get("source")
    generated_at_raw = payload.get("generated_at")

    if not isinstance(aliases_raw, dict) or not all(
        isinstance(symbol, str) and isinstance(primary, str)
        for symbol, primary in aliases_raw.items()
    ):
        raise ValueError("current constituent snapshot aliases must map strings to strings")
    if not isinstance(primary_raw, list) or not all(
        isinstance(item, str) for item in primary_raw
    ):
        raise ValueError("current constituent snapshot primary_tickers must be strings")
    if not isinstance(missing_raw, list) or not all(
        isinstance(item, str) for item in missing_raw
    ):
        raise ValueError("current constituent snapshot missing_from_catalog must be strings")
    if not isinstance(source_raw, str) or not source_raw.strip():
        raise ValueError("current constituent snapshot source is required")
    if not isinstance(generated_at_raw, str):
        raise ValueError("current constituent snapshot generated_at is required")

    normalized_aliases: dict[str, str] = {}
    for raw_symbol, raw_primary in aliases_raw.items():
        symbol = normalize_symbol(raw_symbol)
        primary = normalize_symbol(raw_primary)
        if not symbol or not primary:
            raise ValueError("current constituent symbols and primary tickers must be non-empty")
        previous = normalized_aliases.get(symbol)
        if previous is not None and previous != primary:
            raise ValueError(f"current constituent symbol {symbol} maps to multiple primaries")
        normalized_aliases[symbol] = primary

    primary_tickers = {normalize_symbol(item) for item in primary_raw}
    alias_primary_tickers = set(normalized_aliases.values())
    if alias_primary_tickers != primary_tickers:
        raise ValueError("current constituent snapshot alias targets are inconsistent")

    missing_symbols = {normalize_symbol(item) for item in missing_raw}
    if "" in missing_symbols or missing_symbols.intersection(normalized_aliases):
        raise ValueError("missing catalog symbols must be non-empty and unmapped")
    constituent_symbols = set(normalized_aliases) | missing_symbols
    declared_constituent_count = int(payload.get("constituent_count", -1))
    declared_primary_count = int(payload.get("primary_ticker_count", -1))
    if len(constituent_symbols) != declared_constituent_count:
        raise ValueError("current constituent snapshot constituent_count is inconsistent")
    if len(primary_tickers) != declared_primary_count:
        raise ValueError("current constituent snapshot primary_ticker_count is inconsistent")

    source_observed_at = _parse_timestamp(generated_at_raw)
    snapshot_sha256 = hashlib.sha256(raw).hexdigest()
    seeds = tuple(
        CurrentSecuritySeed(
            symbol=symbol,
            primary_ticker=primary,
            source=source_raw.strip(),
            source_observed_at=source_observed_at,
            snapshot_sha256=snapshot_sha256,
        )
        for symbol, primary in sorted(normalized_aliases.items())
    )
    return CurrentSecurityBootstrapInput(
        source=source_raw.strip(),
        source_observed_at=source_observed_at,
        snapshot_sha256=snapshot_sha256,
        constituent_symbol_count=len(constituent_symbols),
        seeds=seeds,
        missing_catalog_symbols=tuple(sorted(missing_symbols)),
    )


def reconcile_current_constituents(
    snapshot: CurrentSecurityBootstrapInput,
    *,
    production_tickers: Sequence[str],
    identities: Sequence[SecurityIdentityRecord],
) -> dict[str, object]:
    """Check active identities by share class and catalog coverage by primary ticker."""

    missing_symbols = set(snapshot.missing_catalog_symbols)
    constituent_symbols = {seed.symbol for seed in snapshot.seeds} | missing_symbols
    primary_tickers = {seed.primary_ticker for seed in snapshot.seeds}
    snapshot_date = snapshot.source_observed_at.date()
    active_security_ids_by_symbol: dict[str, set[int]] = defaultdict(set)
    for identity in identities:
        if identity.verification_status == "rejected":
            continue
        if identity.effective_from <= snapshot_date and (
            identity.effective_to is None or snapshot_date < identity.effective_to
        ):
            active_security_ids_by_symbol[normalize_symbol(identity.symbol)].add(
                identity.security_id
            )

    ambiguous_symbols = sorted(
        symbol
        for symbol in constituent_symbols
        if len(active_security_ids_by_symbol[symbol]) > 1
    )
    missing_identity_symbols = sorted(
        symbol for symbol in constituent_symbols if not active_security_ids_by_symbol[symbol]
    )
    unresolved = len(ambiguous_symbols) + len(missing_identity_symbols)
    production = {normalize_symbol(symbol) for symbol in production_tickers}
    unresolved_catalog_symbols = missing_symbols - production
    return {
        "snapshot_source": snapshot.source,
        "snapshot_generated_at": snapshot.source_observed_at.isoformat(),
        "snapshot_sha256": snapshot.snapshot_sha256,
        "constituent_symbol_count": len(constituent_symbols),
        "mapped_constituent_symbol_count": len(constituent_symbols - unresolved_catalog_symbols),
        "missing_catalog_symbols": sorted(unresolved_catalog_symbols),
        "primary_ticker_count": len(primary_tickers),
        "production_company_ticker_count": len(production),
        "matched_primary_ticker_count": len(primary_tickers & production),
        "missing_production_primary_tickers": sorted(primary_tickers - production),
        "unexpected_production_tickers": sorted(production - primary_tickers),
        "mapped_production_seed_exact_match": production == primary_tickers,
        "unique_active_security_identity_count": len(constituent_symbols) - unresolved,
        "ambiguous_active_security_identity_symbols": ambiguous_symbols,
        "missing_active_security_identity_symbols": missing_identity_symbols,
        "current_security_identity_complete": unresolved == 0,
        "interpretation": (
            "Current-snapshot reconciliation is a check only; it does not establish any "
            "historical membership start date."
        ),
    }
