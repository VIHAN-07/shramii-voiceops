"""Validation tests for fine-tuning JSONL samples, FAQ pricing integrity, and Pydantic contracts."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from app.schemas.contracts import (
    FIXED_TIME_SLOTS,
    SUPPORTED_APPLIANCES,
    ConfirmationStatus,
    DetailExtraction,
    IntentType,
    LanguageCode,
    UrgencyLevel,
)

# Regexes matching any rupee/INR currency figure across markdown and JSON FAQ files.
_CURRENCY_PREFIX_RE = re.compile(r"(?:₹|\b(?:INR|Rs\.?))\s*(\d[\d,]*)", re.IGNORECASE)
_CURRENCY_SUFFIX_RE = re.compile(r"\b(\d[\d,]*)\s*(?:rupees?|rs\.?|inr|/-)", re.IGNORECASE)
_ALLOWED_FAQ_FEE_NUMBERS = {0, 249}


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    raw_lines = path.read_text(encoding="utf-8").splitlines()
    assert len(raw_lines) == 10, f"Expected EXACTLY 10 lines in {path.name}, got {len(raw_lines)}"
    rows: list[dict[str, Any]] = []
    for idx, line in enumerate(raw_lines, start=1):
        assert line.strip(), f"Line {idx} in {path.name} is blank"
        parsed = json.loads(line)
        assert isinstance(parsed, dict), f"Line {idx} in {path.name} must be a JSON object"
        rows.append(parsed)
    return rows


class TestFineTuningJSONL:
    def test_exactly_10_valid_json_lines_and_schema_compliant(self, project_root: Path) -> None:
        jsonl_path = project_root / "data" / "fine_tuning_samples.jsonl"
        assert jsonl_path.exists(), f"Missing {jsonl_path}"

        rows = _load_jsonl(jsonl_path)
        ids: set[str] = set()
        for idx, row in enumerate(rows, start=1):
            for required_key in ("id", "scenario", "language", "input", "output"):
                assert required_key in row, f"Line {idx} missing key {required_key!r}"
            assert row["id"] not in ids, f"Duplicate sample id {row['id']!r}"
            ids.add(row["id"])

            validated = DetailExtraction.model_validate(row["output"])
            assert validated.language.value == row["language"], (
                f"Sample {row['id']}: outer language {row['language']!r} != "
                f"output.language {validated.language.value!r}"
            )
            assert 0.0 <= validated.confidence <= 1.0

    def test_covers_all_10_required_categories(self, project_root: Path) -> None:
        rows = _load_jsonl(project_root / "data" / "fine_tuning_samples.jsonl")
        parsed = [(r, DetailExtraction.model_validate(r["output"])) for r in rows]

        assert any(
            ext.language == LanguageCode.EN and ext.intent == IntentType.CONFIRM and ext.confirmation_status == ConfirmationStatus.CONFIRMED
            for _, ext in parsed
        ), "Missing English confirm sample"
        assert any(
            ext.language == LanguageCode.HI and ext.intent == IntentType.CONFIRM and ext.confirmation_status == ConfirmationStatus.CONFIRMED
            for _, ext in parsed
        ), "Missing Hindi confirm sample"
        assert any(
            ext.language == LanguageCode.HINGLISH
            and ext.appliance_type == "washing_machine"
            and bool(ext.appliance_problem)
            and bool(ext.landmark)
            for _, ext in parsed
        ), "Missing Hinglish appliance problem + landmark sample"
        assert any(
            ext.intent == IntentType.CANCEL and ext.confirmation_status == ConfirmationStatus.CANCELLED
            for _, ext in parsed
        ), "Missing cancel sample"
        assert any(
            ext.intent == IntentType.RESCHEDULE
            and ext.preferred_time_slot in FIXED_TIME_SLOTS
            and not ext.contradiction_detected
            for _, ext in parsed
        ), "Missing reschedule sample"
        assert any(
            ext.intent == IntentType.AMBIGUOUS
            and ext.preferred_time_slot is None
            and ext.clarification_required
            for _, ext in parsed
        ), "Missing ambiguous slot sample"
        assert any(
            ext.safety_hazard_detected
            and ext.urgency == UrgencyLevel.CRITICAL
            and ext.confirmation_status == ConfirmationStatus.SAFETY_ESCALATED
            for _, ext in parsed
        ), "Missing burning-smell safety sample"
        assert any(
            ext.do_not_call
            and ext.intent == IntentType.DO_NOT_CALL
            and ext.confirmation_status == ConfirmationStatus.DNC_PAUSED
            for _, ext in parsed
        ), "Missing do-not-call sample"
        assert any(
            ext.contradiction_detected
            and ext.confirmation_status == ConfirmationStatus.HUMAN_REVIEW
            and ext.clarification_required
            for _, ext in parsed
        ), "Missing contradiction sample"
        assert any(
            ext.intent == IntentType.UNKNOWN
            and ext.appliance_type is None
            and ext.appliance_problem is None
            and ext.preferred_time_slot is None
            and ext.clarification_required
            for _, ext in parsed
        ), "Missing missing-info sample"

    def test_hinglish_assignment_example_and_null_unknowns(self, project_root: Path) -> None:
        rows = _load_jsonl(project_root / "data" / "fine_tuning_samples.jsonl")
        by_id = {r["id"]: r for r in rows}

        ft03 = DetailExtraction.model_validate(by_id["FT-03"]["output"])
        assert "Hanuman Mandir" in (ft03.landmark or "")
        assert ft03.appliance_type == "washing_machine"
        assert ft03.appliance_problem is not None and "awaaz" in ft03.appliance_problem.lower()
        assert ft03.preferred_time_slot is None
        assert ft03.clarification_required is True

        ft06 = DetailExtraction.model_validate(by_id["FT-06"]["output"])
        assert ft06.preferred_time_slot is None
        assert ft06.preferred_date is None

        ft08 = DetailExtraction.model_validate(by_id["FT-08"]["output"])
        assert ft08.do_not_call is True
        assert ft08.confirmation_status != ConfirmationStatus.CANCELLED


class TestFAQNoFixedRepairQuotes:
    def test_faq_directory_contains_only_inspection_fee_249_or_zero(self, project_root: Path) -> None:
        faq_dir = project_root / "data" / "faq"
        assert faq_dir.is_dir(), f"Missing FAQ directory: {faq_dir}"
        files = sorted(f for f in faq_dir.iterdir() if f.is_file() and f.suffix.lower() in {".md", ".json"})
        assert len(files) >= 5, f"Expected substantial FAQ corpus, found {len(files)} files"

        violations: list[str] = []
        for path in files:
            content = path.read_text(encoding="utf-8")
            for pattern in (_CURRENCY_PREFIX_RE, _CURRENCY_SUFFIX_RE):
                for match in pattern.finditer(content):
                    amount = int(match.group(1).replace(",", ""))
                    if amount not in _ALLOWED_FAQ_FEE_NUMBERS:
                        violations.append(f"{path.name}: {match.group(0)!r} (amount={amount})")

            if path.suffix.lower() == ".json":
                doc = json.loads(content)
                assert doc.get("inspection_fee_inr") == 249
                assert doc.get("final_repair_cost_policy") == "UNKNOWN_BEFORE_PHYSICAL_DIAGNOSIS"
                for entry in doc.get("entries", []):
                    fee = entry.get("fee_inr")
                    if fee is not None and fee not in _ALLOWED_FAQ_FEE_NUMBERS:
                        violations.append(f"{path.name}: entry {entry.get('item')!r} has fee_inr={fee}")

        assert not violations, f"Forbidden fixed repair cost numbers found in data/faq/: {violations}"


class TestDetailExtractionContract:
    @pytest.mark.parametrize(
        "bad_slot",
        ["10:00-12:00", "after lunch", "morning", "18:00-20:00", "09:00 - 11:00", "25:00-27:00"],
    )
    def test_rejects_invalid_slot_labels(self, bad_slot: str) -> None:
        with pytest.raises(ValidationError):
            DetailExtraction(preferred_time_slot=bad_slot)

    @pytest.mark.parametrize("valid_slot", FIXED_TIME_SLOTS)
    def test_accepts_fixed_slot_labels(self, valid_slot: str) -> None:
        ext = DetailExtraction(preferred_time_slot=valid_slot)
        assert ext.preferred_time_slot == valid_slot

    @pytest.mark.parametrize(
        "bad_date",
        ["2026-13-01", "2026-02-30", "29-12-2026", "tomorrow", "kal", "not-a-date"],
    )
    def test_rejects_invalid_iso_dates(self, bad_date: str) -> None:
        with pytest.raises(ValidationError):
            DetailExtraction(preferred_date=bad_date)

    def test_accepts_null_unknown_fields_and_forbids_extras(self) -> None:
        ext = DetailExtraction(
            customer_id=None,
            visit_id=None,
            appliance_type=None,
            appliance_problem=None,
            landmark=None,
            preferred_date=None,
            preferred_time_slot=None,
            clarification_question=None,
            additional_notes=None,
        )
        assert ext.appliance_type is None
        assert ext.preferred_time_slot is None
        assert ext.preferred_date is None

        with pytest.raises(ValidationError):
            DetailExtraction.model_validate({"unknown_extra_field": "unexpected"})

    @pytest.mark.parametrize("bad_conf", [-0.01, 1.01, 2.5])
    def test_rejects_out_of_range_confidence(self, bad_conf: float) -> None:
        with pytest.raises(ValidationError):
            DetailExtraction(confidence=bad_conf)

    @pytest.mark.parametrize(
        ("alias", "expected"),
        [
            ("fridge", "refrigerator"),
            ("Fridge", "refrigerator"),
            ("air conditioner", "ac"),
            ("air-conditioner", "ac"),
            ("water heater", "geyser"),
            ("water-purifier", "ro_purifier"),
            ("RO", "ro_purifier"),
            ("oven", "microwave"),
            ("washer", "washing_machine"),
            ("washing_machine", "washing_machine"),
        ],
    )
    def test_normalizes_appliance_aliases(self, alias: str, expected: str) -> None:
        ext = DetailExtraction(appliance_type=alias)
        assert ext.appliance_type == expected
        assert ext.appliance_type in SUPPORTED_APPLIANCES

    @pytest.mark.parametrize("unsupported", ["tesla", "television", "laptop", "car", ""])
    def test_unsupported_or_blank_appliance_becomes_null(self, unsupported: str) -> None:
        ext = DetailExtraction(appliance_type=unsupported)
        assert ext.appliance_type is None
