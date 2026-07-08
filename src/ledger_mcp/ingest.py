"""The import pipeline: parse -> validate -> normalize -> persist.

This module wires the other layers together. It is intentionally the only place
that knows about all of them, so each individual layer stays decoupled.
"""

from __future__ import annotations

import hashlib
from datetime import date
from pathlib import Path

from .classification import ClassificationRuleset
from .db import Database, LedgerRepository
from .models import ImportSummary, RawEntry
from .money import ZERO
from .normalize import normalize_entries
from .parsers import ParseResult, ParserRegistry, default_registry
from .validation import reconcile, validate_entries

__all__ = ["import_entries", "import_file"]


def import_file(
    path: str | Path,
    *,
    database: Database,
    registry: ParserRegistry = default_registry,
    parser_name: str | None = None,
    ruleset: ClassificationRuleset | None = None,
    today: date | None = None,
) -> ImportSummary:
    """Import a ledger file end to end.

    Args:
        path: File to import.
        database: Target database.
        registry: Parser registry to select from.
        parser_name: Force a specific parser; otherwise auto-detected.
        ruleset: Classification ruleset; a sensible default is used if omitted.
        today: Reference date for validation (injectable for deterministic tests).

    Returns:
        An :class:`ImportSummary`. Re-importing identical file content is a
        no-op (deduplicated by content hash).
    """
    file_path = Path(path)
    parser = registry.get(parser_name) if parser_name else registry.for_file(file_path)
    content_hash = _hash_file(file_path)
    result = parser.parse(file_path)
    return _persist(
        result,
        database=database,
        ruleset=ruleset or ClassificationRuleset(),
        today=today,
        content_hash=content_hash,
    )


def import_entries(
    entries: list[RawEntry],
    *,
    database: Database,
    source_name: str = "in-memory",
    parser: str = "manual",
    ruleset: ClassificationRuleset | None = None,
    today: date | None = None,
) -> ImportSummary:
    """Import already-parsed entries (used by tests and custom pipelines)."""
    result = ParseResult(entries=entries, source_name=source_name, parser=parser)
    return _persist(
        result,
        database=database,
        ruleset=ruleset or ClassificationRuleset(),
        today=today,
        content_hash=None,
    )


def _persist(
    result: ParseResult,
    *,
    database: Database,
    ruleset: ClassificationRuleset,
    today: date | None,
    content_hash: str | None,
) -> ImportSummary:
    validation = validate_entries(result.entries, today=today)
    warnings = [f"row {issue.index}: {issue.message}" for issue in validation.issues]
    reconciled = reconcile(validation.valid)
    normalized = normalize_entries(validation.valid, ruleset)

    with database.session() as session:
        repo = LedgerRepository(session)
        if content_hash is not None:
            prior = repo.find_batch_by_hash(content_hash)
            if prior is not None:
                return ImportSummary(
                    batch_id=prior.id,
                    source_name=result.source_name,
                    parser=result.parser,
                    transactions_imported=0,
                    warnings=[*warnings, "content already imported; skipped"],
                    reconciled=reconciled,
                )

        batch = repo.create_batch(
            source_name=result.source_name,
            parser=result.parser,
            created_at=today or date.today(),
            content_hash=content_hash,
        )

        accounts_created = 0
        seen_accounts: set[str] = set()
        imported_total = ZERO
        for item in normalized:
            existing = repo.get_account(item.account.name) is not None
            account_orm = repo.get_or_create_account(item.account)
            if not existing and item.account.name not in seen_accounts:
                accounts_created += 1
            seen_accounts.add(item.account.name)
            repo.add_transaction(item.transaction, account_id=account_orm.id, batch_id=batch.id)
            imported_total += item.transaction.amount

        return ImportSummary(
            batch_id=batch.id,
            source_name=result.source_name,
            parser=result.parser,
            transactions_imported=len(normalized),
            accounts_created=accounts_created,
            rows_skipped=len(validation.errors),
            warnings=warnings,
            reconciled=reconciled,
            imported_total=imported_total,
        )


def _hash_file(path: Path) -> str:
    """SHA-256 of a file's bytes, for idempotent re-imports."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()
