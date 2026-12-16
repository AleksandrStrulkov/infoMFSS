from __future__ import annotations

from io import BytesIO

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from openpyxl import Workbook

from infoMFSS.admin_import import import_beacons_from_excel
from infoMFSS.models import Beacon, InclinedBlocks, NumberMine, Tunnel

pytestmark = pytest.mark.django_db(transaction=True)

HEADERS = ["designation", "number_mine", "mac_address", "serial_number", "minor", "data", "tunnel", "inclined_blocks"]


def excel(rows: list[list[object]], headers: list[str] | None = None) -> SimpleUploadedFile:
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.append(headers or HEADERS)
    for row in rows:
        sheet.append(row)
    stream = BytesIO()
    workbook.save(stream)
    workbook.close()
    return SimpleUploadedFile("beacons.xlsx", stream.getvalue())


def row(
    index: int = 1, mine: str = "Mine 1", tunnel: str | None = "Tunnel 1", block: str | None = None
) -> list[object]:
    return [f"B{index}", mine, f"00:00:00:00:00:{index:02d}", f"S{index}", str(index), "01.12.2026", tunnel, block]


@pytest.fixture
def mine() -> NumberMine:
    return NumberMine.objects.create(title="Mine 1")


def test_creates_tunnel_and_preserves_model_defaults(mine: NumberMine) -> None:
    block = InclinedBlocks.objects.create(title="Block 1", number_mine=mine)
    assert import_beacons_from_excel(excel([row(block="Block 1")])) == (1, 0, [])
    beacon = Beacon.objects.get()
    tunnel = Tunnel.objects.get()
    assert beacon.tunnel_id == tunnel.pk
    assert (tunnel.title, tunnel.number_mine_id, tunnel.inclined_blocks_id) == ("Tunnel 1", mine.pk, block.pk)
    assert tunnel.name_slag == f"Tunnel 1 {block} "
    assert tunnel.tuf_bool is False and tunnel.inclined_bool is False
    assert tunnel.description is None


def test_tunnel_matching_is_not_substring(mine: NumberMine) -> None:
    other = Tunnel.objects.create(title="Tunnel 10", number_mine=mine)
    assert import_beacons_from_excel(excel([row()])) == (1, 0, [])
    assert Beacon.objects.get().tunnel_id != other.pk
    assert Tunnel.objects.count() == 2


def test_reuses_case_insensitive_match_and_reimports(mine: NumberMine) -> None:
    tunnel = Tunnel.objects.create(title="Tunnel 1", number_mine=mine, description="Keep")
    rows = [row(tunnel="  tUNNEL 1  "), row(2)]
    for _ in range(2):
        assert import_beacons_from_excel(excel(rows)) == (2, 0, [])
    assert Tunnel.objects.count() == 1
    assert set(Beacon.objects.values_list("tunnel_id", flat=True)) == {tunnel.pk}
    tunnel.refresh_from_db()
    assert tunnel.title == "Tunnel 1" and tunnel.description == "Keep"


def test_matching_is_scoped_to_mine(mine: NumberMine) -> None:
    other = NumberMine.objects.create(title="Mine 2")
    assert import_beacons_from_excel(excel([row(), row(2, mine=other.title)])) == (2, 0, [])
    assert Tunnel.objects.count() == 2
    for beacon in Beacon.objects.select_related("tunnel"):
        assert beacon.tunnel.number_mine_id == beacon.number_mine_id


@pytest.mark.parametrize("old_block", [None, "Block 2"])
def test_explicit_block_does_not_reassign_existing_tunnel(mine: NumberMine, old_block: str | None) -> None:
    block = InclinedBlocks.objects.create(title="Block 1", number_mine=mine)
    previous = InclinedBlocks.objects.create(title=old_block, number_mine=mine) if old_block else None
    tunnel = Tunnel.objects.create(title="Tunnel 1", number_mine=mine, inclined_blocks=previous)
    assert import_beacons_from_excel(excel([row(block="  bLOCK 1  ")])) == (1, 0, [])
    tunnel.refresh_from_db()
    assert tunnel.inclined_blocks_id == (previous.pk if previous else None)
    assert Beacon.objects.get().tunnel.inclined_blocks_id == block.pk
    assert Tunnel.objects.count() == 2


def test_ambiguous_tunnel_requires_block(mine: NumberMine) -> None:
    blocks = [InclinedBlocks.objects.create(title=f"Block {i}", number_mine=mine) for i in (1, 2)]
    tunnels = [Tunnel.objects.create(title="Tunnel 1", number_mine=mine, inclined_blocks=block) for block in blocks]
    result = import_beacons_from_excel(excel([row(), row(2, block="Block 2")]))
    assert result[:2] == (1, 1)
    assert "Строка 2" in result[2][0] and "неоднозначна" in result[2][0]
    assert Beacon.objects.get().tunnel_id == tunnels[1].pk


def test_duplicate_tunnels_are_not_arbitrarily_selected(mine: NumberMine) -> None:
    for _ in range(2):
        Tunnel.objects.create(title="Tunnel 1", number_mine=mine)
    result = import_beacons_from_excel(excel([row()]))
    assert result[:2] == (0, 1)
    assert "неоднозначна" in result[2][0]
    assert not Beacon.objects.exists()


def test_no_block_reuses_one_tunnel_without_inference(mine: NumberMine) -> None:
    block = InclinedBlocks.objects.create(title="Block 1", number_mine=mine)
    tunnel = Tunnel.objects.create(title="Tunnel 1", number_mine=mine, inclined_blocks=block)
    assert import_beacons_from_excel(excel([row()])) == (1, 0, [])
    beacon = Beacon.objects.get()
    assert beacon.tunnel_id == tunnel.pk and beacon.inclined_blocks_id is None


@pytest.mark.parametrize("value", [None, "", "   "])
def test_explicit_empty_tunnel_clears_existing_link(mine: NumberMine, value: str | None) -> None:
    assert import_beacons_from_excel(excel([row()])) == (1, 0, [])
    assert import_beacons_from_excel(excel([row(tunnel=value)])) == (1, 0, [])
    beacon = Beacon.objects.get()
    beacon.refresh_from_db()
    assert beacon.tunnel_id is None
    assert Tunnel.objects.count() == 1


def test_missing_column_preserves_link_but_rejects_cross_mine(mine: NumberMine) -> None:
    assert import_beacons_from_excel(excel([row()])) == (1, 0, [])
    beacon = Beacon.objects.get()
    tunnel_id = beacon.tunnel_id
    assert import_beacons_from_excel(excel([row()[:6]], HEADERS[:6])) == (1, 0, [])
    beacon.refresh_from_db()
    assert beacon.tunnel_id == tunnel_id
    NumberMine.objects.create(title="Mine 2")
    result = import_beacons_from_excel(excel([row(mine="Mine 2")[:6]], HEADERS[:6]))
    assert result[:2] == (0, 1)
    beacon.refresh_from_db()
    assert beacon.number_mine_id == mine.pk and beacon.tunnel_id == tunnel_id
    assert import_beacons_from_excel(excel([row(2, mine="Mine 2")[:6]], HEADERS[:6])) == (1, 0, [])
    assert Beacon.objects.get(designation="B2").tunnel_id is None


@pytest.mark.parametrize(
    "invalid", ["empty", "unknown", "substring", "all", "duplicate", "block", "foreign_block", "duplicate_block"]
)
def test_invalid_references_reject_without_writes(mine: NumberMine, invalid: str) -> None:
    values = row()
    if invalid == "empty":
        values[1] = " "
    elif invalid == "unknown":
        values[1] = "Unknown"
    elif invalid == "substring":
        values[1] = "Mine"
    elif invalid == "all":
        NumberMine.objects.create(title="Все шахты")
        values[1] = "Все шахты"
    elif invalid == "duplicate":
        NumberMine.objects.create(title="mINE 1")
    elif invalid == "block":
        values[7] = "Missing block"
    elif invalid == "foreign_block":
        other = NumberMine.objects.create(title="Mine 2")
        InclinedBlocks.objects.create(title="Block", number_mine=other)
        values[7] = "Block"
    else:
        for _ in range(2):
            InclinedBlocks.objects.create(title="Block", number_mine=mine)
        values[7] = "Block"
    assert import_beacons_from_excel(excel([values]))[:2] == (0, 1)
    assert not Beacon.objects.exists() and not Tunnel.objects.exists()


@pytest.mark.parametrize("length", [101, 100, 94])
def test_title_and_generated_slug_limits(mine: NumberMine, length: int) -> None:
    result = import_beacons_from_excel(excel([row(tunnel="T" * length)]))
    assert result[:2] == (0, 1)
    assert not Tunnel.objects.exists() and not Beacon.objects.exists()


def test_slug_boundary_and_block_overflow(mine: NumberMine) -> None:
    assert import_beacons_from_excel(excel([row(tunnel="T" * 93)])) == (1, 0, [])
    assert len(Tunnel.objects.get().name_slag) == 100
    InclinedBlocks.objects.create(title="B" * 95, number_mine=mine)
    assert import_beacons_from_excel(excel([row(2, block="B" * 95)]))[:2] == (0, 1)
    assert Tunnel.objects.count() == 1


@pytest.mark.parametrize("field_index", [2, 3, 4, 5])
def test_conflicts_and_invalid_date_preserve_beacon_and_rollback_tunnel(mine: NumberMine, field_index: int) -> None:
    assert import_beacons_from_excel(excel([row(), row(2, tunnel="Original")])) == (2, 0, [])
    values = row(2, tunnel="Must rollback")
    values[field_index] = row()[field_index] if field_index != 5 else "not a date"
    assert import_beacons_from_excel(excel([values]))[:2] == (0, 1)
    beacon = Beacon.objects.get(designation="B2")
    beacon.refresh_from_db()
    assert beacon.tunnel.title == "Original"
    assert not Tunnel.objects.filter(title="Must rollback").exists()


def test_save_failure_rolls_back_tunnel_and_continues_in_autocommit(
    mine: NumberMine, monkeypatch: pytest.MonkeyPatch
) -> None:
    from django.db import IntegrityError, connection

    assert connection.get_autocommit()
    original_save = Beacon.save

    def fail_first(beacon: Beacon, *args: object, **kwargs: object) -> None:
        if beacon.designation == "B1":
            assert Tunnel.objects.filter(title="Rolled back").exists()
            raise IntegrityError("Forced Beacon failure")
        original_save(beacon, *args, **kwargs)

    monkeypatch.setattr(Beacon, "save", fail_first)
    result = import_beacons_from_excel(excel([row(tunnel="Rolled back"), row(2, tunnel="Saved")]))
    assert result[:2] == (1, 1)
    assert "Строка 2" in result[2][0]
    assert not Tunnel.objects.filter(title="Rolled back").exists()
    assert Beacon.objects.get().tunnel.title == "Saved"


def test_admin_multipart_messages_and_relations(mine: NumberMine, client: Client) -> None:
    from users.models import User

    administrator = User.objects.create(email="beacon-admin@example.invalid", is_staff=True, is_superuser=True)
    client.force_login(administrator)
    admin_client = client
    from django.contrib.messages import get_messages
    from django.urls import reverse

    url = reverse("admin:infoMFSS_beacon_import_excel")
    response = admin_client.get(url)
    assert response.status_code == 200
    assert "name_slag" in response.content.decode()
    values = row(2)
    values[5] = "bad date"
    response = admin_client.post(url, {"excel_file": excel([row(), values])})
    assert response.status_code == 302
    assert response.url == reverse("admin:infoMFSS_beacon_changelist")
    messages = [str(message) for message in get_messages(response.wsgi_request)]
    assert any("Успешно импортировано биконов: 1" in message for message in messages)
    assert any("Ошибок при импорте: 1" in message and "Строка 3" in message for message in messages)
    beacon = Beacon.objects.get()
    beacon.refresh_from_db()
    assert beacon.tunnel.title == "Tunnel 1"


def test_anonymous_upload_does_not_write(mine: NumberMine, client: Client) -> None:
    from django.urls import reverse

    response = client.post(reverse("admin:infoMFSS_beacon_import_excel"), {"excel_file": excel([row()])})
    assert response.status_code == 302
    assert not Beacon.objects.exists() and not Tunnel.objects.exists()


def test_parallel_imports_serialize_on_postgresql_mine_lock(mine: NumberMine, monkeypatch: pytest.MonkeyPatch) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from django.db import close_old_connections, connection, connections

    from infoMFSS import admin_import

    assert connection.vendor == "postgresql", "Concurrency proof requires PostgreSQL"
    first_locked, release_first, second_started = Event(), Event(), Event()
    original_resolve = admin_import.resolve_mine

    def controlled_resolve(title: str) -> NumberMine:
        from threading import current_thread

        if current_thread().name.endswith("_0"):
            resolved = original_resolve(title)
            first_locked.set()
            assert release_first.wait(10)
            return resolved
        second_started.set()
        return original_resolve(title)

    monkeypatch.setattr(admin_import, "resolve_mine", controlled_resolve)

    def run_import(index: int) -> tuple[int, int, list[str]]:
        close_old_connections()
        try:
            return import_beacons_from_excel(excel([row(index)]))
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(run_import, 1)
        assert first_locked.wait(10)
        second = executor.submit(run_import, 2)
        try:
            assert second_started.wait(10)
            # PostgreSQL itself must report the second backend waiting for a lock.
            import time

            deadline = time.monotonic() + 10
            blocked = False
            while time.monotonic() < deadline:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT EXISTS (SELECT 1 FROM pg_stat_activity "
                        "WHERE datname = current_database() AND pid <> pg_backend_pid() "
                        "AND wait_event_type = 'Lock' AND query ILIKE '%%FOR UPDATE%%')"
                    )
                    blocked = cursor.fetchone()[0]
                if blocked:
                    break
            assert blocked, "Second independent PostgreSQL connection did not wait for the mine lock"
        finally:
            release_first.set()
        assert first.result(timeout=10) == (1, 0, [])
        assert second.result(timeout=10) == (1, 0, [])
    assert Tunnel.objects.count() == 1
    assert Beacon.objects.count() == 2
    assert len(set(Beacon.objects.values_list("tunnel_id", flat=True))) == 1


@pytest.mark.parametrize("field_index", [2, 3, 4])
def test_new_beacon_unique_conflict_does_not_leave_tunnel(mine: NumberMine, field_index: int) -> None:
    assert import_beacons_from_excel(excel([row()])) == (1, 0, [])
    values = row(2, tunnel="Must rollback")
    values[field_index] = row()[field_index]
    result = import_beacons_from_excel(excel([values]))
    assert result[:2] == (0, 1) and len(result[2]) == 1
    assert Beacon.objects.count() == 1
    assert not Tunnel.objects.filter(title="Must rollback").exists()


def test_other_fields_alias_headers_and_skipped_rows_remain_compatible(mine: NumberMine) -> None:
    from datetime import date

    headers = [
        "Обозн. в проекте",
        "Шахта",
        "MAC-адрес",
        "Зав. №",
        "МИНОР",
        "Дата монтажа",
        "Выработка",
        "Уклонный блок",
        "Подсистема",
        "Пикет",
        "Установлен",
    ]
    values = row(tunnel="  New  tunnel-1  ") + ["Test subsystem", "ПК-15", "Да"]
    skipped = row(2)
    skipped[0] = " "
    assert import_beacons_from_excel(excel([[None] * len(headers), skipped, values], headers)) == (1, 0, [])
    beacon = Beacon.objects.get()
    assert beacon.subsystem == "Test subsystem" and beacon.picket == "ПК-15"
    assert beacon.execution_bool is True and beacon.data == date(2026, 12, 1)
    assert beacon.tunnel.title == "New  tunnel-1"
    assert (beacon.mac_address, beacon.serial_number, beacon.minor) == tuple(row()[2:5])


def test_update_designation_assigns_new_tunnel(mine: NumberMine) -> None:
    assert import_beacons_from_excel(excel([row()])) == (1, 0, [])
    beacon = Beacon.objects.get()
    assert import_beacons_from_excel(excel([row(tunnel="Replacement")])) == (1, 0, [])
    beacon.refresh_from_db()
    assert beacon.tunnel.title == "Replacement"
    assert Beacon.objects.count() == 1


@pytest.mark.parametrize("value", [None, " "])
def test_new_beacon_explicit_empty_tunnel_is_none(mine: NumberMine, value: str | None) -> None:
    assert import_beacons_from_excel(excel([row(tunnel=value)])) == (1, 0, [])
    assert Beacon.objects.get().tunnel_id is None
    assert not Tunnel.objects.exists()


def test_duplicate_tunnels_with_explicit_block_reject_row(mine: NumberMine) -> None:
    block = InclinedBlocks.objects.create(title="Block 1", number_mine=mine)
    for _ in range(2):
        Tunnel.objects.create(title="Tunnel 1", number_mine=mine, inclined_blocks=block)
    result = import_beacons_from_excel(excel([row(block="Block 1")]))
    assert result[:2] == (0, 1) and "неоднозначна" in result[2][0]
    assert not Beacon.objects.exists()


def test_missing_mine_header_keeps_file_contract(mine: NumberMine) -> None:
    headers = [header for header in HEADERS if header != "number_mine"]
    values = row()
    del values[1]
    result = import_beacons_from_excel(excel([values], headers))
    assert result[:2] == (0, 0)
    assert "number_mine" in result[2][0]
    assert not Beacon.objects.exists() and not Tunnel.objects.exists()
