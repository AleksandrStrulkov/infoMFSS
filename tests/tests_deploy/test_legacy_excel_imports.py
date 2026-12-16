from __future__ import annotations

from collections.abc import Callable
from datetime import date
from io import BytesIO

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import Workbook

from infoMFSS import admin_import
from infoMFSS.models import (
    BranchesBox,
    Cable,
    CableMagazine,
    Equipment,
    EquipmentInstallation,
    Execution,
    InclinedBlocks,
    NumberMine,
    PointPhone,
    Subsystem,
    Tunnel,
    Unit,
    Violations,
)

pytestmark = pytest.mark.django_db

Importer = Callable[[SimpleUploadedFile], tuple[int, int, list[str]]]
IMPORTERS: list[Importer] = [
    admin_import.import_tunnels_from_excel,
    admin_import.import_equipment_from_excel,
    admin_import.import_pointphones_from_excel,
    admin_import.import_branchesbox_from_excel,
    admin_import.import_equipmentinstallation_from_excel,
    admin_import.import_cablemagazine_from_excel,
    admin_import.import_execution_from_excel,
    admin_import.import_violations_from_excel,
]


def spreadsheet(headers: list[str], rows: list[list[object]]) -> SimpleUploadedFile:
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.append(headers)
    for row in rows:
        sheet.append(row)
    stream = BytesIO()
    workbook.save(stream)
    workbook.close()
    return SimpleUploadedFile("regression.xlsx", stream.getvalue())


@pytest.mark.parametrize("importer", IMPORTERS)
def test_import_rejects_corrupt_workbook(importer: Importer) -> None:
    success, errors, messages = importer(SimpleUploadedFile("broken.xlsx", b"not an Excel archive"))
    assert (success, errors) == (0, 0)
    assert len(messages) == 1
    assert "Ошибка при чтении Excel файла" in messages[0]


@pytest.mark.parametrize("importer", IMPORTERS)
def test_import_rejects_header_only_workbook(importer: Importer) -> None:
    success, errors, messages = importer(spreadsheet(["unrelated"], []))
    assert (success, errors) == (0, 0)
    assert len(messages) == 1
    assert "Файл пуст" in messages[0]


@pytest.mark.parametrize("importer", IMPORTERS)
def test_import_requires_recognized_columns(importer: Importer) -> None:
    success, errors, messages = importer(spreadsheet(["unrelated"], [["value"]]))
    assert (success, errors) == (0, 1 if importer is admin_import.import_execution_from_excel else 0)
    assert len(messages) == 1
    assert "колон" in messages[0] or "Должно быть указано" in messages[0]


@pytest.fixture
def topology() -> tuple[NumberMine, InclinedBlocks, Tunnel, Subsystem]:
    mine = NumberMine.objects.create(title="Нефтешахта №1", slug="mine-one")
    block = InclinedBlocks.objects.create(title="Блок-42", number_mine=mine)
    tunnel = Tunnel.objects.create(title="Штрек-42", number_mine=mine, inclined_blocks=block)
    subsystem = Subsystem.objects.create(title="АТС", slug="ats")
    return mine, block, tunnel, subsystem


def test_equipment_import_creates_updates_truncates_and_skips() -> None:
    subsystem = Subsystem.objects.create(title="АТС")
    headers = ["title", "device_type", "subsystem", "description"]
    assert admin_import.import_equipment_from_excel(
        spreadsheet(
            headers,
            [
                ["Телефон", "Т" * 60, "АТС", " first "],
                [None] * 4,
                [None, "ignored", None, None],
                [" " * 3, None, None, None],
            ],
        )
    ) == (1, 0, [])
    equipment = Equipment.objects.get(title="Телефон")
    assert equipment.device_type == "Т" * 50
    assert equipment.subsystem == subsystem
    assert equipment.description == "first"
    assert admin_import.import_equipment_from_excel(
        spreadsheet(
            headers,
            [
                ["Телефон", "new", "АТС", "updated"],
                ["Other", None, "missing", None],
            ],
        )
    ) == (2, 0, [])
    equipment.refresh_from_db()
    assert equipment.description == "updated"
    assert Equipment.objects.count() == 2
    assert Equipment.objects.get(title="Other").subsystem is None


def test_tunnel_import_scopes_block_and_updates_flags(topology: tuple) -> None:
    mine, block, tunnel, _ = topology
    headers = ["title", "number_mine", "inclined_blocks", "tuf_bool", "inclined_bool", "description"]
    result = admin_import.import_tunnels_from_excel(
        spreadsheet(
            headers,
            [
                [tunnel.title, mine.title, block.title, "да", "true", "updated"],
                ["New", mine.title, "unknown", "нет", "0", None],
                ["Missing", None, None, None, None, None],
                ["Unknown", "unknown", None, None, None, None],
            ],
        )
    )
    assert result[:2] == (2, 2)
    assert "Шахта не указана" in result[2][0]
    assert "не найдена" in result[2][1]
    tunnel.refresh_from_db()
    assert tunnel.tuf_bool and tunnel.inclined_bool
    assert tunnel.description == "updated"
    assert tunnel.inclined_blocks == block
    assert Tunnel.objects.get(title="New").inclined_blocks is None
    assert not Tunnel.objects.filter(title="Missing").exists()


def test_phone_import_roundtrip_and_required_values(topology: tuple) -> None:
    mine, block, tunnel, _ = topology
    headers = [
        "title",
        "number_mine",
        "subscriber_number",
        "tunnel",
        "inclined_blocks",
        "picket",
        "serial_number",
        "device_type",
        "description",
    ]
    row = ["ТА-42", mine.title, "12345", tunnel.title, block.title, "ПК42", "serial", "phone", "first"]
    for description in ("first", "updated"):
        row[-1] = description
        assert admin_import.import_pointphones_from_excel(spreadsheet(headers, [row])) == (1, 0, [])
    phone = PointPhone.objects.get()
    assert phone.number_mine == mine and phone.tunnel == tunnel and phone.inclined_blocks == block
    assert (phone.subscriber_number, phone.picket, phone.serial_number, phone.device_type) == (
        "12345",
        "ПК42",
        "serial",
        "phone",
    )
    assert phone.description == "updated"
    rows = [["Missing mine", None, "1"], ["Unknown mine", "unknown", "1"], ["No number", mine.title, None]]
    result = admin_import.import_pointphones_from_excel(spreadsheet(headers[:3], rows))
    assert result[:2] == (0, 3)
    assert "Абонентский номер не указан" in result[2][-1]
    assert PointPhone.objects.count() == 1


def test_box_import_roundtrip_and_unknown_mine(topology: tuple) -> None:
    mine, block, tunnel, subsystem = topology
    equipment = Equipment.objects.create(title="Switch")
    installation = EquipmentInstallation.objects.create(title=equipment, name="EQ42", number_mine=mine)
    headers = [
        "title",
        "number_mine",
        "tunnel",
        "inclined_blocks",
        "subsystem",
        "equipment",
        "picket",
        "boolean_block",
        "ip_address",
        "serial_number",
        "device_type",
        "description",
    ]
    row = [
        "КР42",
        mine.title,
        tunnel.title,
        block.title,
        subsystem.title,
        installation.name,
        "ПК42",
        "да",
        "10.0.0.1",
        "serial",
        "box",
        "first",
    ]
    for description in ("first", "updated"):
        row[-1] = description
        assert admin_import.import_branchesbox_from_excel(spreadsheet(headers, [row])) == (1, 0, [])
    box = BranchesBox.objects.get()
    assert (box.number_mine, box.tunnel, box.inclined_blocks, box.subsystem) == (mine, tunnel, block, subsystem)
    assert box.boolean_block
    assert box.ip_address == "10.0.0.1"
    assert box.description == "updated"
    result = admin_import.import_branchesbox_from_excel(spreadsheet(headers[:2], [["bad", "unknown"], ["bad", None]]))
    assert result[:2] == (0, 2)
    assert BranchesBox.objects.count() == 1


def test_installation_import_copies_topology_and_updates(topology: tuple) -> None:
    mine, block, tunnel, subsystem = topology
    equipment = Equipment.objects.create(title="Switch")
    headers = [
        "title",
        "name",
        "number_mine",
        "tunnel",
        "inclined_blocks",
        "subsystem",
        "picket",
        "ip_address",
        "serial_number",
        "device_type",
        "description",
    ]
    row = [
        equipment.title,
        "EQ42",
        mine.title,
        tunnel.title,
        block.title,
        subsystem.title,
        "ПК42",
        "10.0.0.1",
        "serial",
        "switch",
        "first",
    ]
    for description in ("first", "updated"):
        row[-1] = description
        assert admin_import.import_equipmentinstallation_from_excel(spreadsheet(headers, [row])) == (1, 0, [])
    installation = EquipmentInstallation.objects.get()
    assert installation.title == equipment
    assert (installation.number_mine, installation.tunnel, installation.inclined_blocks) == (mine, tunnel, block)
    assert installation.subsystem == subsystem
    assert installation.description == "updated" and installation.picket == "ПК42"
    result = admin_import.import_equipmentinstallation_from_excel(spreadsheet(["title"], [["missing"]]))
    assert result[:2] == (0, 1)
    assert "не найдено" in result[2][0]


def test_cable_journal_import_endpoints_and_length(topology: tuple) -> None:
    mine, block, _, subsystem = topology
    cable = Cable.objects.create(title="Кабель42")
    unit = Unit.objects.create(title="м.")
    equipment = Equipment.objects.create(title="Switch")
    origin = EquipmentInstallation.objects.create(title=equipment, name="From", number_mine=mine)
    target = EquipmentInstallation.objects.create(title=equipment, name="To", number_mine=mine)
    headers = ["cable", "subsystem", "number_mine", "distance", "unit", "inclined_blocks", "track_from", "track_to"]
    row = [cable.title, subsystem.title, mine.title, "12", unit.title, block.title, origin.name, target.name]
    assert admin_import.import_cablemagazine_from_excel(spreadsheet(headers, [row])) == (1, 0, [])
    magazine = CableMagazine.objects.get()
    assert magazine.distance == 12
    assert magazine.track_from == origin and magazine.track_to == target
    assert magazine.name == "From/To"
    assert magazine.inclined_blocks == block
    assert admin_import.import_cablemagazine_from_excel(spreadsheet(headers, [row])) == (1, 0, [])
    assert CableMagazine.objects.count() == 1
    row[3] = "invalid"
    result = admin_import.import_cablemagazine_from_excel(spreadsheet(headers, [row]))
    assert result[:2] == (0, 1)
    assert result[2]
    magazine.refresh_from_db()
    assert magazine.distance == 12


def test_execution_import_links_equipment_and_updates(topology: tuple) -> None:
    mine, _, _, _ = topology
    equipment = Equipment.objects.create(title="Switch")
    installation = EquipmentInstallation.objects.create(title=equipment, name="EQ42", number_mine=mine)
    headers = [
        "equipment_install",
        "number_mine",
        "equipment_title",
        "execution_bool",
        "date_start",
        "date_end",
        "description",
    ]
    row = [installation.name, mine.title, equipment.title, "выполнено", "01.12.2026", "02.12.2026", "finished"]
    assert admin_import.import_execution_from_excel(spreadsheet(headers, [row])) == (1, 0, [])
    execution = Execution.objects.get()
    assert execution.equipment_install == installation and execution.execution_bool
    assert execution.date_start == date(2026, 12, 1) and execution.date_end == date(2026, 12, 2)
    installation.refresh_from_db()
    assert installation.equipment_bool == execution
    row[3] = "нет"
    assert admin_import.import_execution_from_excel(spreadsheet(headers, [row])) == (1, 0, [])
    execution.refresh_from_db()
    assert not execution.execution_bool
    assert Execution.objects.count() == 1
    result = admin_import.import_execution_from_excel(spreadsheet(headers, [["unknown", mine.title, equipment.title]]))
    assert result[:2] == (0, 1)
    assert "не найдено" in result[2][0]


def test_violation_import_upserts_identified_acts(topology: tuple) -> None:
    mine, _, _, _ = topology
    headers = ["number_act", "date_act", "issued_by_act", "number_mine", "title", "execution_bool"]
    row = ["ACT42", "01.12.2026", "Inspector", mine.title, "Violation", "нет"]
    assert admin_import.import_violations_from_excel(spreadsheet(headers, [row])) == (1, 0, [])
    row[-1] = "устранено"
    assert admin_import.import_violations_from_excel(spreadsheet(headers, [row])) == (1, 0, [])
    violation = Violations.objects.get()
    assert violation.date_act == date(2026, 12, 1)
    assert violation.issued_by_act == "Inspector" and violation.execution_bool
    assert violation.number_mine == mine and violation.title == "Violation"
    result = admin_import.import_violations_from_excel(
        spreadsheet(headers, [[None, None, None, "unknown"], [None, None, None, None, "missing"]])
    )
    assert result[:2] == (0, 2)
    assert Violations.objects.count() == 1
