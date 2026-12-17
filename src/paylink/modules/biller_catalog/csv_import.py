"""Bulk CSV import and export for the biller catalog.

The console uploads one CSV of companies at the end of the day instead of
adding them one at a time. Parsing and validation live here so the HTTP layer
stays thin: :meth:`BillerCsvImporter.preview` reads the file and says what
would happen without writing anything, and :meth:`BillerCsvImporter.run`
creates only the rows that passed validation.

A row is one company, plus an optional first service, so a file that came out
of ``export_csv`` can be uploaded again unchanged.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterable, Mapping
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from paylink.modules.biller_catalog.configuration import (
    adapter_kinds as registered_adapter_kinds,
)
from paylink.modules.biller_catalog.configuration import configured_billers
from paylink.modules.biller_catalog.models import (
    BillerRecord,
    BillerServiceRecord,
)
from paylink.modules.biller_catalog.service import (
    BillerCatalog,
    CatalogConfigurationError,
    CatalogConflict,
    NewService,
)

MAX_CSV_BYTES = 512 * 1024
MAX_ROWS = 500
ADAPTER_KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_-]*$")
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

STATUS_CREATE = "create"
STATUS_SKIP = "skip"
STATUS_INVALID = "invalid"
STATUS_CREATED = "created"
STATUS_SKIPPED = "skipped"
STATUS_FAILED = "failed"

REQUIRED_COLUMNS = ("name", "adapter_key")
EXPORT_COLUMNS = (
    "name",
    "adapter_key",
    "adapter_kind",
    "active",
    "service_name",
    "minimum_amount",
    "maximum_amount",
    "required_inputs",
)

# One canonical column per accepted header, so a file exported from Excel or
# from this console is read the same way.
COLUMN_ALIASES = {
    "name": "name",
    "company": "name",
    "company_name": "name",
    "biller": "name",
    "biller_name": "name",
    "adapter_key": "adapter_key",
    "adapter": "adapter_key",
    "key": "adapter_key",
    "code": "adapter_key",
    "adapter_kind": "adapter_kind",
    "adapter_type": "adapter_kind",
    "protocol": "adapter_kind",
    "protocol_adapter": "adapter_kind",
    "active": "active",
    "enabled": "active",
    "status": "active",
    "service_name": "service_name",
    "service": "service_name",
    "minimum_amount": "minimum_amount",
    "min_amount": "minimum_amount",
    "min": "minimum_amount",
    "maximum_amount": "maximum_amount",
    "max_amount": "maximum_amount",
    "max": "maximum_amount",
    "required_inputs": "required_inputs",
    "fields": "required_inputs",
    "required_fields": "required_inputs",
}

TRUE_WORDS = {"true", "yes", "y", "1", "on", "active", "enabled"}
FALSE_WORDS = {"false", "no", "n", "0", "off", "inactive", "disabled"}


class CsvImportError(Exception):
    """The file cannot be read at all: no row can be planned from it."""


class ImportRow(BaseModel):
    line: int
    name: str = ""
    adapter_key: str = ""
    adapter_kind: str | None = None
    service_name: str | None = None
    minimum_amount: Decimal | None = None
    maximum_amount: Decimal | None = None
    active: bool = True
    required_inputs: list[str] = Field(default_factory=list)
    status: str = STATUS_INVALID
    reason: str | None = None


class ImportPreview(BaseModel):
    rows: list[ImportRow]
    total: int
    will_create: int
    will_skip: int
    invalid: int
    ignored_columns: list[str]
    adapter_keys: list[str]
    adapter_kinds: list[str]


class ImportResult(BaseModel):
    rows: list[ImportRow]
    total: int
    created: int
    skipped: int
    failed: int
    ignored_columns: list[str]
    adapter_keys: list[str]
    adapter_kinds: list[str]


def _normalise_header(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")


def _read_table(text: str) -> tuple[list[dict[str, str]], list[str]]:
    """Read the CSV into canonical rows. Raises when the header is unusable."""
    try:
        delimiter = csv.Sniffer().sniff(text[:4096], delimiters=",;\t").delimiter
    except csv.Error:
        delimiter = ","

    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    mapping: dict[int, str] = {}
    ignored: list[str] = []
    rows: list[dict[str, str]] = []
    header_seen = False

    for record in reader:
        if not any(cell.strip() for cell in record):
            continue
        if not header_seen:
            header_seen = True
            for index, raw in enumerate(record):
                canonical = COLUMN_ALIASES.get(_normalise_header(raw))
                if canonical is None:
                    if raw.strip():
                        ignored.append(raw.strip())
                elif canonical not in mapping.values():
                    mapping[index] = canonical
            continue
        row = {"_line": str(reader.line_num)}
        for index, canonical in mapping.items():
            row[canonical] = record[index].strip() if index < len(record) else ""
        rows.append(row)

    if not header_seen:
        raise CsvImportError(
            "The file is empty. It needs a header row and at least one company below it."
        )
    missing = [name for name in REQUIRED_COLUMNS if name not in mapping.values()]
    if missing:
        found = ", ".join(sorted(set(mapping.values()))) or "nothing"
        raise CsvImportError(
            "The file needs a column for "
            + " and ".join(f"'{name}'" for name in missing)
            + f". It has: {found}."
        )
    return rows, ignored


def _parse_amount(value: str) -> Decimal | None:
    if not value:
        return None
    try:
        amount = Decimal(value)
    except InvalidOperation:
        return None
    if not amount.is_finite() or amount < 0 or amount.as_tuple().exponent < -2:
        return None
    return amount


def _parse_bool(value: str) -> bool | None:
    word = value.strip().lower()
    if word in TRUE_WORDS:
        return True
    if word in FALSE_WORDS:
        return False
    return None


def _unquote_formula(value: str) -> str:
    """Undo the guard ``_guard_formula`` adds on export."""
    text = value.strip()
    if len(text) > 1 and text[0] == "'" and text[1] in FORMULA_PREFIXES:
        return text[1:]
    return text


def _guard_formula(value: str) -> str:
    """Stop a spreadsheet from running a cell that starts like a formula."""
    if value and value[0] in FORMULA_PREFIXES:
        return f"'{value}"
    return value


class BillerCsvImporter:
    """Plan and apply one uploaded CSV against the catalog."""

    def __init__(
        self,
        session: Session,
        *,
        adapter_keys: Iterable[str] = (),
        default_adapter_kind: str | None = None,
    ) -> None:
        self._session = session
        self._adapter_keys = sorted({str(key) for key in adapter_keys})
        self._kinds = registered_adapter_kinds()
        self._default_kind = (default_adapter_kind or "").strip() or None
        if self._default_kind is not None and self._default_kind not in self._kinds:
            raise CsvImportError(
                f"'{self._default_kind}' is not a protocol adapter. "
                f"Use one of: {', '.join(self._kinds)}."
            )

    def preview(self, text: str) -> ImportPreview:
        rows, ignored = self._plan(text)
        return ImportPreview(
            rows=rows,
            total=len(rows),
            will_create=sum(1 for row in rows if row.status == STATUS_CREATE),
            will_skip=sum(1 for row in rows if row.status == STATUS_SKIP),
            invalid=sum(1 for row in rows if row.status == STATUS_INVALID),
            ignored_columns=ignored,
            adapter_keys=self._adapter_keys,
            adapter_kinds=self._kinds,
        )

    def run(self, text: str) -> ImportResult:
        rows, ignored = self._plan(text)
        catalog = BillerCatalog(self._session)
        created = skipped = failed = 0
        for row in rows:
            if row.status == STATUS_SKIP:
                row.status = STATUS_SKIPPED
                skipped += 1
                continue
            if row.status == STATUS_INVALID:
                row.status = STATUS_FAILED
                failed += 1
                continue
            service = None
            if row.service_name:
                service = NewService(
                    name=row.service_name,
                    minimum_amount=row.minimum_amount or Decimal("0.00"),
                    maximum_amount=row.maximum_amount or Decimal("0.00"),
                    required_inputs=tuple(row.required_inputs),
                )
            try:
                catalog.create_biller(
                    name=row.name,
                    adapter_key=row.adapter_key,
                    active=row.active,
                    service=service,
                    note="CSV import",
                    adapter_kind=row.adapter_kind,
                )
            except (CatalogConflict, CatalogConfigurationError):
                row.status = STATUS_FAILED
                row.reason = "Another biller already uses this name or adapter key"
                failed += 1
            else:
                row.status = STATUS_CREATED
                row.reason = None
                created += 1
        return ImportResult(
            rows=rows,
            total=len(rows),
            created=created,
            skipped=skipped,
            failed=failed,
            ignored_columns=ignored,
            adapter_keys=self._adapter_keys,
            adapter_kinds=self._kinds,
        )

    # ------------------------------------------------------------------ #

    def _plan(self, text: str) -> tuple[list[ImportRow], list[str]]:
        body = text.lstrip("\ufeff")
        if not body.strip():
            raise CsvImportError("The file is empty.")
        if len(body.encode("utf-8")) > MAX_CSV_BYTES:
            raise CsvImportError(
                f"The file is larger than {MAX_CSV_BYTES // 1024} KB. Split it into smaller files."
            )
        raw_rows, ignored = _read_table(body)
        if not raw_rows:
            raise CsvImportError("The file has a header row but no companies below it.")
        if len(raw_rows) > MAX_ROWS:
            raise CsvImportError(
                f"The file has {len(raw_rows)} rows. Upload at most {MAX_ROWS} at a time."
            )

        existing_keys = {key for key in self._session.scalars(select(BillerRecord.adapter_key))}
        existing_names = {
            name.casefold() for name in self._session.scalars(select(BillerRecord.name))
        }
        seen_keys: set[str] = set()
        planned = [
            self._plan_row(raw, existing_keys, existing_names, seen_keys) for raw in raw_rows
        ]
        return planned, ignored

    def _plan_row(
        self,
        raw: dict[str, str],
        existing_keys: set[str],
        existing_names: set[str],
        seen_keys: set[str],
    ) -> ImportRow:
        name = _unquote_formula(raw.get("name", ""))
        adapter_key = _unquote_formula(raw.get("adapter_key", ""))
        row = ImportRow(line=int(raw.get("_line") or 0), name=name, adapter_key=adapter_key)
        problems: list[str] = []

        if not name:
            problems.append("name is empty")
        elif len(name) > 120:
            problems.append("name is longer than 120 characters")

        if not adapter_key:
            problems.append("adapter_key is empty")
        elif len(adapter_key) > 80 or not ADAPTER_KEY_PATTERN.match(adapter_key):
            problems.append("adapter_key must start with a letter and use only a-z, 0-9, _ or -")

        kind_text = raw.get("adapter_kind", "") or self._default_kind or ""
        if kind_text:
            if kind_text not in self._kinds:
                problems.append("adapter_kind must be one of: " + ", ".join(self._kinds))
            else:
                row.adapter_kind = kind_text

        active_text = raw.get("active", "")
        if active_text:
            active = _parse_bool(active_text)
            if active is None:
                problems.append("active must be true or false")
            else:
                row.active = active

        service_name = raw.get("service_name", "")
        minimum_text = raw.get("minimum_amount", "")
        maximum_text = raw.get("maximum_amount", "")
        fields_text = raw.get("required_inputs", "")

        if service_name:
            row.service_name = service_name
            if len(service_name) > 120:
                problems.append("service_name is longer than 120 characters")
            minimum = _parse_amount(minimum_text)
            maximum = _parse_amount(maximum_text)
            if minimum is None:
                problems.append("minimum_amount must be a number, 0 or more, with 2 decimals")
            elif maximum is None:
                problems.append("maximum_amount must be a number, 0 or more, with 2 decimals")
            elif maximum < minimum:
                problems.append("maximum_amount must be at least minimum_amount")
            else:
                row.minimum_amount = minimum
                row.maximum_amount = maximum
            if fields_text:
                field_names = [
                    item.strip() for item in re.split(r"[;,]", fields_text) if item.strip()
                ]
                if any(len(item) > 120 for item in field_names):
                    problems.append("a required input name is longer than 120 characters")
                if len(field_names) != len({item.casefold() for item in field_names}):
                    problems.append("required_inputs repeats a field name")
                row.required_inputs = field_names
        elif minimum_text or maximum_text:
            problems.append("service_name is required when amounts are given")

        if problems:
            row.status = STATUS_INVALID
            row.reason = "; ".join(problems)
            return row

        if adapter_key in existing_keys:
            row.status = STATUS_SKIP
            row.reason = "A biller with this adapter key already exists"
            return row
        if name.casefold() in existing_names:
            row.status = STATUS_SKIP
            row.reason = "A biller with this name already exists"
            return row
        if row.adapter_kind is None and adapter_key not in self._adapter_keys:
            # Without a protocol the runtime cannot route a payment to it.
            row.status = STATUS_INVALID
            row.reason = "adapter_kind is required for a new company, one of: " + ", ".join(
                self._kinds
            )
            return row
        if adapter_key in seen_keys:
            row.status = STATUS_INVALID
            row.reason = "The same adapter key appears earlier in this file"
            return row

        seen_keys.add(adapter_key)
        row.status = STATUS_CREATE
        return row


def export_csv(session: Session) -> str:
    """The catalog as CSV: one row per service, ready to be uploaded again."""
    billers = list(
        session.scalars(
            select(BillerRecord)
            .options(
                selectinload(BillerRecord.services).selectinload(
                    BillerServiceRecord.required_inputs
                )
            )
            .order_by(BillerRecord.name)
        ).unique()
    )

    configured = configured_billers()

    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(EXPORT_COLUMNS)
    for biller in billers:
        spec = configured.get(biller.adapter_key)
        kind = str(spec.get("adapter") or "") if isinstance(spec, Mapping) else ""
        services: list[BillerServiceRecord | None] = sorted(
            biller.services, key=lambda service: service.name
        ) or [None]
        for service in services:
            writer.writerow(
                [
                    _guard_formula(biller.name),
                    _guard_formula(biller.adapter_key),
                    _guard_formula(kind),
                    "true" if biller.active else "false",
                    _guard_formula(service.name) if service else "",
                    format(service.minimum_amount, "f") if service else "",
                    format(service.maximum_amount, "f") if service else "",
                    ";".join(sorted(required.field_name for required in service.required_inputs))
                    if service
                    else "",
                ]
            )
    # The BOM keeps Arabic names readable when the file is opened in Excel.
    return "\ufeff" + buffer.getvalue()
