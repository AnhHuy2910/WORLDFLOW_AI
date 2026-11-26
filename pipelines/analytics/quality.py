
"""Generic data-quality validation for immutable analytics snapshots.

This module is pure validation logic:
- No database access.
- No environment-variable access.
- No file writes.
- No assumptions about gameplay-specific columns.
"""

from __future__ import annotations

import hashlib
import json
import math
import operator

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass


class QualityValidationError(ValueError):
    """Raised when the quality schema or validation input is invalid."""


@dataclass(frozen=True, slots=True)
class ConsistencyRule:
    """Compare two fields or a field against a constant."""

    name: str
    left_field: str
    operator: str
    right_field: str | None = None
    right_value: object | None = None


@dataclass(frozen=True, slots=True)
class QualitySchema:
    """Caller-defined validation rules."""

    field_types: Mapping[str, type]
    required_fields: frozenset[str] = frozenset()
    nullable_fields: frozenset[str] = frozenset()
    unique_keys: tuple[tuple[str, ...], ...] = ()
    numeric_ranges: Mapping[
        str, tuple[int | float | None, int | float | None]
    ] | None = None
    allowed_values: Mapping[str, frozenset[object]] | None = None
    consistency_rules: tuple[ConsistencyRule, ...] = ()


@dataclass(frozen=True, slots=True)
class QualityIssue:
    rule: str
    row_number: int | None
    field: str | None
    message: str


@dataclass(frozen=True, slots=True)
class QualityReport:
    passed: bool
    rows_checked: int
    error_count: int
    error_counts: Mapping[str, int]
    issues: tuple[QualityIssue, ...]
    checksum_sha256: str
    expected_row_count: int
    actual_row_count: int


_OPERATORS = {
    "eq": operator.eq,
    "ne": operator.ne,
    "lt": operator.lt,
    "le": operator.le,
    "gt": operator.gt,
    "ge": operator.ge,
}


def _reject_duplicate_keys(pairs):
    result = {}

    for key, value in pairs:
        if key in result:
            raise QualityValidationError(
                "Duplicate JSON object key detected"
            )
        result[key] = value

    return result


def _reject_nonstandard_constant(value):
    raise QualityValidationError(
        f"Non-standard JSON numeric constant: {value}"
    )


def _validate_schema(schema: QualitySchema) -> None:
    """Validate the caller-defined schema before processing records."""

    if type(schema) is not QualitySchema:
        raise TypeError("schema must be an exact QualitySchema")

    if not isinstance(schema.field_types, Mapping):
        raise QualityValidationError("field_types must be a mapping")

    if not schema.field_types:
        raise QualityValidationError("field_types cannot be empty")

    for name, expected_type in schema.field_types.items():
        if type(name) is not str or not name:
            raise QualityValidationError("Invalid field name")

        if type(expected_type) is not type:
            raise QualityValidationError(
                f"Invalid expected type for field: {name}"
            )

    known_fields = set(schema.field_types)

    # Required fields
    if type(schema.required_fields) is not frozenset:
        raise QualityValidationError(
            "required_fields must be a frozenset"
        )

    if any(
        type(field) is not str or not field
        for field in schema.required_fields
    ):
        raise QualityValidationError("Invalid required field name")

    if not schema.required_fields <= known_fields:
        raise QualityValidationError(
            "required_fields contains unknown fields"
        )

    # Nullable fields
    if type(schema.nullable_fields) is not frozenset:
        raise QualityValidationError(
            "nullable_fields must be a frozenset"
        )

    if any(
        type(field) is not str or not field
        for field in schema.nullable_fields
    ):
        raise QualityValidationError("Invalid nullable field name")

    if not schema.nullable_fields <= known_fields:
        raise QualityValidationError(
            "nullable_fields contains unknown fields"
        )

    # Unique keys
    if type(schema.unique_keys) is not tuple:
        raise QualityValidationError(
            "unique_keys must be a tuple"
        )

    for key_group in schema.unique_keys:
        if (
            type(key_group) is not tuple
            or not key_group
            or any(
                type(field) is not str or not field
                for field in key_group
            )
            or not set(key_group) <= known_fields
        ):
            raise QualityValidationError(
                "Invalid unique key definition"
            )

    # Numeric ranges
    if schema.numeric_ranges is not None:
        if not isinstance(schema.numeric_ranges, Mapping):
            raise QualityValidationError(
                "numeric_ranges must be a mapping"
            )

        for field, bounds in schema.numeric_ranges.items():
            if type(field) is not str or field not in known_fields:
                raise QualityValidationError(
                    f"Unknown range field: {field}"
                )

            if type(bounds) is not tuple or len(bounds) != 2:
                raise QualityValidationError(
                    f"Invalid range definition: {field}"
                )

            lower, upper = bounds

            for bound in (lower, upper):
                if bound is not None:
                    if type(bound) not in (int, float):
                        raise QualityValidationError(
                            f"Invalid numeric bound: {field}"
                        )

                    try:
                        finite = math.isfinite(bound)
                    except (OverflowError, TypeError):
                        finite = False

                    if not finite:
                        raise QualityValidationError(
                            f"Non-finite numeric bound: {field}"
                        )

            if (
                lower is not None
                and upper is not None
                and lower > upper
            ):
                raise QualityValidationError(
                    f"Invalid range order: {field}"
                )

            if schema.field_types[field] not in (int, float):
                raise QualityValidationError(
                    f"Range field must have int or float type: {field}"
                )

    # Allowed values
    if schema.allowed_values is not None:
        if not isinstance(schema.allowed_values, Mapping):
            raise QualityValidationError(
                "allowed_values must be a mapping"
            )

        for field, values in schema.allowed_values.items():
            if type(field) is not str or field not in known_fields:
                raise QualityValidationError(
                    f"Unknown allowed-values field: {field}"
                )

            if type(values) is not frozenset:
                raise QualityValidationError(
                    f"Allowed values must be a frozenset: {field}"
                )

    # Consistency rules
    if type(schema.consistency_rules) is not tuple:
        raise QualityValidationError(
            "consistency_rules must be a tuple"
        )

    for rule in schema.consistency_rules:
        if type(rule) is not ConsistencyRule:
            raise QualityValidationError(
                "Invalid consistency rule"
            )

        if (
            type(rule.name) is not str
            or not rule.name
            or type(rule.left_field) is not str
            or rule.left_field not in known_fields
            or type(rule.operator) is not str
            or rule.operator not in _OPERATORS
        ):
            raise QualityValidationError(
                "Invalid consistency rule definition"
            )

        has_right_field = rule.right_field is not None
        has_right_value = rule.right_value is not None

        if has_right_field == has_right_value:
            raise QualityValidationError(
                "Consistency rule must define exactly one right operand"
            )

        if has_right_field:
            if (
                type(rule.right_field) is not str
                or rule.right_field not in known_fields
            ):
                raise QualityValidationError(
                    "Unknown consistency right_field"
                )


def _valid_operand(value, expected_type) -> bool:
    """Return whether a consistency operand has a valid field value."""

    if value is None or type(value) is not expected_type:
        return False

    if type(value) is float and not math.isfinite(value):
        return False

    return True


def validate_snapshot(
    payload: bytes,
    schema: QualitySchema,
    *,
    expected_checksum: str,
    expected_row_count: int,
) -> QualityReport:
    """Validate JSONL bytes against caller-defined quality rules."""

    _validate_schema(schema)

    if type(payload) is not bytes:
        raise TypeError("payload must be bytes")

    if (
        type(expected_checksum) is not str
        or len(expected_checksum) != 64
        or any(
            character not in "0123456789abcdef"
            for character in expected_checksum
        )
    ):
        raise QualityValidationError("Invalid expected checksum")

    if (
        type(expected_row_count) is not int
        or expected_row_count < 0
    ):
        raise QualityValidationError("Invalid expected row count")

    actual_checksum = hashlib.sha256(payload).hexdigest()

    issues: list[QualityIssue] = []
    counts: Counter[str] = Counter()

    # Keep original JSONL line numbers for accurate issue reporting.
    records: list[tuple[int, dict]] = []

    def add_issue(rule, row_number, field, message):
        issues.append(
            QualityIssue(
                rule=rule,
                row_number=row_number,
                field=field,
                message=message,
            )
        )
        counts[rule] += 1

    # 1. Check checksum
    if actual_checksum != expected_checksum:
        add_issue(
            "integrity",
            None,
            None,
            "Snapshot checksum does not match manifest",
        )

    # 2. Decode UTF-8
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError:
        add_issue(
            "structure",
            None,
            None,
            "Snapshot is not valid UTF-8",
        )
        text = ""

    # 3. Split JSONL lines.
    # Remove only the final empty segment created by a trailing LF.
    lines = text.split("\n")

    if lines and lines[-1] == "":
        lines.pop()

    # 4. Validate each JSONL row
    for row_number, line in enumerate(lines, start=1):

        if not line.strip():
            add_issue(
                "structure",
                row_number,
                None,
                "Empty JSONL line",
            )
            continue

        try:
            record = json.loads(
                line,
                object_pairs_hook=_reject_duplicate_keys,
                parse_constant=_reject_nonstandard_constant,
            )
        except (
            json.JSONDecodeError,
            QualityValidationError,
        ):
            add_issue(
                "structure",
                row_number,
                None,
                "Invalid JSON object or duplicate JSON key",
            )
            continue

        if type(record) is not dict:
            add_issue(
                "structure",
                row_number,
                None,
                "Each JSONL row must be an object",
            )
            continue

        records.append((row_number, record))

        expected_fields = set(schema.field_types)
        actual_fields = set(record)

        # 4.1 Completeness
        for field in sorted(expected_fields - actual_fields):
            if field in schema.required_fields:
                add_issue(
                    "completeness",
                    row_number,
                    field,
                    "Required field is missing",
                )

        # 4.2 Unexpected fields
        for field in sorted(actual_fields - expected_fields):
            add_issue(
                "validity",
                row_number,
                field,
                "Unexpected field",
            )

        # 4.3 Type, null, range, allowed-values validation
        for field in sorted(actual_fields & expected_fields):
            value = record[field]
            expected_type = schema.field_types[field]

            if value is None:
                if field not in schema.nullable_fields:
                    add_issue(
                        "completeness",
                        row_number,
                        field,
                        "Null value is not allowed",
                    )
                continue

            if type(value) is not expected_type:
                add_issue(
                    "validity",
                    row_number,
                    field,
                    "Value has an incorrect type",
                )
                continue

            if type(value) is float and not math.isfinite(value):
                add_issue(
                    "validity",
                    row_number,
                    field,
                    "Non-finite float is not allowed",
                )
                continue

            # Numeric range
            if field in (schema.numeric_ranges or {}):
                lower, upper = schema.numeric_ranges[field]

                if lower is not None and value < lower:
                    add_issue(
                        "range",
                        row_number,
                        field,
                        "Value is below minimum",
                    )

                if upper is not None and value > upper:
                    add_issue(
                        "range",
                        row_number,
                        field,
                        "Value is above maximum",
                    )

            # Allowed values
            if field in (schema.allowed_values or {}):
                try:
                    allowed = value in schema.allowed_values[field]
                except TypeError:
                    allowed = False

                if not allowed:
                    add_issue(
                        "validity",
                        row_number,
                        field,
                        "Value is not in allowed values",
                    )

        # 4.4 Consistency checks
        # This loop belongs inside validate_snapshot, not _validate_schema.
        for rule in schema.consistency_rules:

            if rule.left_field not in record:
                continue

            left = record[rule.left_field]
            left_type = schema.field_types[rule.left_field]

            if not _valid_operand(left, left_type):
                continue

            if rule.right_field is not None:
                if rule.right_field not in record:
                    continue

                right = record[rule.right_field]
                right_type = schema.field_types[rule.right_field]

                if not _valid_operand(right, right_type):
                    continue
            else:
                right = rule.right_value

            try:
                consistent = _OPERATORS[rule.operator](left, right)
            except (TypeError, ValueError, OverflowError):
                consistent = False

            if not consistent:
                add_issue(
                    "consistency",
                    row_number,
                    rule.left_field,
                    f"Consistency rule failed: {rule.name}",
                )

    # 5. Row count integrity
    actual_row_count = len(lines)

    if actual_row_count != expected_row_count:
        add_issue(
            "integrity",
            None,
            None,
            "Snapshot row count does not match expected count",
        )

    # 6. Uniqueness
    # Check only when all key fields are present and non-null.
    for key_group in schema.unique_keys:
        seen = set()

        for row_number, record in records:
            if not all(
                field in record and record[field] is not None
                for field in key_group
            ):
                continue

            key = tuple(
                record[field]
                for field in key_group
            )

            try:
                duplicate = key in seen
                seen.add(key)
            except TypeError:
                add_issue(
                    "uniqueness",
                    row_number,
                    ",".join(key_group),
                    "Unique key contains an unhashable value",
                )
                continue

            if duplicate:
                add_issue(
                    "uniqueness",
                    row_number,
                    ",".join(key_group),
                    "Duplicate unique key",
                )

    # 7. Return quality report
    return QualityReport(
        passed=not issues,
        rows_checked=len(records),
        error_count=len(issues),
        error_counts=dict(counts),
        issues=tuple(issues),
        checksum_sha256=actual_checksum,
        expected_row_count=expected_row_count,
        actual_row_count=actual_row_count,
    )
 