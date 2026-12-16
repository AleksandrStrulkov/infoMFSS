from __future__ import annotations

from datetime import date, datetime

import pytest

from infoMFSS.admin_import_utils import (
    find_column_mapping,
    get_foreign_key_object,
    normalize_header,
    parse_date,
    truncate_field,
)
from infoMFSS.models import InclinedBlocks, NumberMine


@pytest.mark.parametrize("value,expected", [(None, None), ("  ШАХТА\r\n  номер  ", "шахта номер"), (123, "123")])
def test_header_normalization(value: object, expected: str | None) -> None:
    assert normalize_header(value) == expected


def test_column_aliases_keep_first_match_and_ignore_empty_headers() -> None:
    assert find_column_mapping(
        [None, " Шахта ", "Шахта дубль", "Описание объекта"],
        {
            "mine": ["mine", "шахта"],
            "description": ["описание"],
            "missing": ["absent"],
        },
    ) == {"mine": 1, "description": 3}


@pytest.mark.parametrize(
    "value", ["01.12.2026", "01/12/2026", "2026-12-01", "01.12.26", "01/12/26", datetime(2026, 12, 1, 12)]
)
def test_date_parser_accepts_supported_formats(value: object) -> None:
    assert parse_date(value) == date(2026, 12, 1)


@pytest.mark.parametrize("value", [None, "", "31.02.2026", "not a date", 123])
def test_date_parser_rejects_invalid_values(value: object) -> None:
    assert parse_date(value) is None


@pytest.mark.parametrize(
    "value,limit,expected", [(None, 5, ""), ("  abc  ", 5, "abc"), ("abcdef", 3, "abc"), (123456, 3, "123")]
)
def test_truncate_field_trims_and_enforces_limit(value: object, limit: int, expected: str) -> None:
    assert truncate_field(value, limit) == expected


@pytest.mark.django_db
def test_foreign_key_lookup_respects_additional_mine_scope() -> None:
    first = NumberMine.objects.create(title="Нефтешахта №1")
    second = NumberMine.objects.create(title="Нефтешахта №2")
    InclinedBlocks.objects.create(title="Блок", number_mine=first)
    expected = InclinedBlocks.objects.create(title="Блок", number_mine=second)
    assert get_foreign_key_object(InclinedBlocks, "title", " блок ", {"number_mine": second}) == expected
    assert get_foreign_key_object(NumberMine, "title", None) is None
    assert get_foreign_key_object(NumberMine, "title", "   ") is None
    assert get_foreign_key_object(NumberMine, "title", "unknown", row_idx=42) is None
