from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from urllib.parse import parse_qs, urlsplit

import pytest
from django.db import connection
from django.http import HttpResponse
from django.test import Client, RequestFactory
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from infoMFSS.models import (
    Beacon,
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
    Visual,
)
from infoMFSS.params import FilterParams
from infoMFSS.services import BeaconFilterService, BoxFilterService, CableFilterService, EquipmentFilterService
from tests.factories import UserFactory


@pytest.mark.django_db
def test_beacon_post_follow_finds_selected_block(client: Client) -> None:
    mine = NumberMine.objects.create(title="Нефтешахта №1")
    block = InclinedBlocks.objects.create(title="12", number_mine=mine)
    other = InclinedBlocks.objects.create(title="13", number_mine=mine)
    expected = Beacon.objects.create(
        designation="SELECTED-BEACON",
        number_mine=mine,
        inclined_blocks=block,
        data=date(2026, 12, 17),
        execution_bool=True,
    )
    pending = Beacon.objects.create(
        designation="PENDING-BEACON",
        number_mine=mine,
        inclined_blocks=block,
        data=date(2026, 12, 17),
        execution_bool=False,
    )
    excluded = Beacon.objects.create(
        designation="OTHER-BEACON",
        number_mine=mine,
        inclined_blocks=other,
        data=date(2026, 12, 17),
        execution_bool=True,
    )
    client.force_login(UserFactory(is_active=True, is_activated=True))
    redirect = client.post(reverse("mfss:beacon"), {"number_mines": mine.title, "incl_blocks": block.title})
    assert redirect.status_code == 302
    response = client.get(redirect.url)
    assert response.status_code == 200
    assert set(response.context["beacon_list"]) == {expected, pending}
    assert expected.designation in response.content.decode()
    assert excluded.designation not in response.content.decode()
    assert "error_message" not in response.context
    assert response.context["beacon_total"] == 2
    assert response.context["beacon_true_count"] == 1
    assert parse_qs(urlsplit(redirect.url).query)["incl_blocks"] == [block.title]


@dataclass(frozen=True)
class ReportData:
    mine: NumberMine
    block: InclinedBlocks
    other_block: InclinedBlocks
    subsystem: Subsystem
    equipment: Equipment
    cable: Cable


@pytest.fixture
def report_data(client: Client) -> ReportData:
    mine = NumberMine.objects.create(title="Нефтешахта №1")
    block = InclinedBlocks.objects.create(title="12 (особый) & + # =", number_mine=mine)
    other = InclinedBlocks.objects.create(title="Другой блок", number_mine=mine)
    subsystem = Subsystem.objects.create(title="Связь & + # =")
    equipment = Equipment.objects.create(title="Телефон & + # =", subsystem=subsystem)
    cable = Cable.objects.create(title="Кабель & + # =")
    client.force_login(UserFactory(is_active=True, is_activated=True))
    return ReportData(mine, block, other, subsystem, equipment, cable)


def create_report_record(
    route: str, data: ReportData, block: InclinedBlocks, name: str, completed: bool = True
) -> Beacon | BranchesBox | Execution:
    tunnel = Tunnel.objects.create(title=name, number_mine=data.mine, inclined_blocks=block)
    installation = EquipmentInstallation.objects.create(
        title=data.equipment,
        name=name,
        number_mine=data.mine,
        inclined_blocks=block,
        subsystem=data.subsystem,
        tunnel=tunnel,
    )
    if route == "beacon":
        return Beacon.objects.create(
            designation=name,
            number_mine=data.mine,
            inclined_blocks=block,
            tunnel=tunnel,
            data=date(2026, 12, 17),
            execution_bool=completed,
        )
    if route == "box":
        return BranchesBox.objects.create(
            title=name,
            number_mine=data.mine,
            inclined_blocks=block,
            subsystem=data.subsystem,
            tunnel=tunnel,
            equipment=installation,
        )
    if route == "equipment":
        return Execution.objects.create(equipment_install=installation, execution_bool=completed)
    magazine = CableMagazine.objects.create(
        cable=data.cable,
        number_mine=data.mine,
        inclined_blocks=block,
        subsystem=data.subsystem,
        distance=25,
        unit=Unit.objects.create(title="м."),
        track_from=installation,
        track_to=installation,
    )
    return Execution.objects.create(cable_magazine=magazine, execution_bool=completed)


def post_report(
    client: Client, route: str, data: ReportData, block: InclinedBlocks, mine: NumberMine | None = None
) -> HttpResponse:
    return client.post(
        reverse(f"mfss:{route}"),
        {
            "number_mines": (mine or data.mine).title,
            "incl_blocks": block.title,
            "subsystems": data.subsystem.title,
            "equipment": data.equipment.title,
            "cable": data.cable.title,
        },
    )


@pytest.mark.django_db
@pytest.mark.parametrize("route", ["beacon", "box", "equipment", "cable"])
def test_report_round_trip_and_direct_get(route: str, client: Client, report_data: ReportData) -> None:
    data = report_data
    expected = create_report_record(route, data, data.block, "MATCH-ROW")
    create_report_record(route, data, data.other_block, "EXCLUDED-ROW")
    pending = create_report_record(route, data, data.block, "PENDING-ROW", completed=False)
    redirect = post_report(client, route, data, data.block)
    assert redirect.status_code == 302
    query = parse_qs(urlsplit(redirect.url).query)
    assert query["incl_blocks"] == [data.block.title]
    assert query["mine"] == [data.mine.title]
    if route != "beacon":
        assert query["subsystem"] == [data.subsystem.title]
    if route in {"equipment", "cable"}:
        assert query[route] == [getattr(data, route).title]
    response = client.get(redirect.url)
    rows = {expected, pending} if route in {"beacon", "box"} else {expected}
    assert set(response.context[f"{route}_list"]) == rows
    assert "MATCH-ROW" in response.content.decode()
    assert "EXCLUDED-ROW" not in response.content.decode()
    if route in {"equipment", "cable"}:
        assert "PENDING-ROW" not in response.content.decode()
    assert "error_message" not in response.context
    direct = client.get(reverse(f"mfss:{route}"), {key: value[0] for key, value in query.items()})
    assert set(direct.context[f"{route}_list"]) == rows
    empty = client.get(reverse(f"mfss:{route}"))
    assert not empty.context[f"{route}_list"]
    missing = client.get(reverse(f"mfss:{route}"), {"mine": data.mine.title, "incl_blocks": "missing"})
    assert missing.status_code == 200
    assert not missing.context[f"{route}_list"]
    assert "Данные отсутствуют" in missing.content.decode()


@pytest.mark.django_db
@pytest.mark.parametrize("route", ["beacon", "box", "equipment", "cable"])
@pytest.mark.parametrize("linked", [True, False])
@pytest.mark.parametrize("all_mines", [True, False])
def test_all_blocks_sentinel_does_not_filter(
    route: str, linked: bool, all_mines: bool, client: Client, report_data: ReportData
) -> None:
    data = report_data
    sentinel = InclinedBlocks.objects.create(title="Все уклонные блоки", number_mine=data.mine if linked else None)
    mine = NumberMine.objects.create(title="Все шахты") if all_mines else data.mine
    first = create_report_record(route, data, data.block, "FIRST")
    second = create_report_record(route, data, data.other_block, "SECOND")
    redirect = post_report(client, route, data, sentinel, mine)
    assert redirect.status_code == 302
    assert parse_qs(urlsplit(redirect.url).query)["incl_blocks"] == [sentinel.title]
    response = client.get(redirect.url)
    assert response.status_code == 200
    assert set(response.context[f"{route}_list"]) == {first, second}
    assert "error_message" not in response.context


@pytest.mark.django_db
@pytest.mark.parametrize("route", ["beacon", "box", "equipment", "cable"])
@pytest.mark.parametrize("all_mines", [True, False])
def test_invalid_mine_block_remains_form_error(
    route: str, all_mines: bool, client: Client, report_data: ReportData
) -> None:
    mine = NumberMine.objects.create(title="Все шахты" if all_mines else "Нефтешахта №2")
    response = post_report(client, route, report_data, report_data.block, mine)
    assert response.status_code == 200
    assert response.context["form"].errors
    assert "incl_blocks" in response.context["form"].errors


@pytest.mark.django_db
@pytest.mark.parametrize("route", ["beacon", "box", "equipment", "cable"])
def test_services_intersect_mine_block_and_ignore_sentinel(route: str, report_data: ReportData) -> None:
    data = report_data
    expected = create_report_record(route, data, data.block, "MATCH")
    other = create_report_record(route, data, data.other_block, "OTHER")
    services = {
        "beacon": BeaconFilterService,
        "box": BoxFilterService,
        "equipment": EquipmentFilterService,
        "cable": CableFilterService,
    }
    service = services[route]
    factory = RequestFactory()

    def filtered(mine: str, block: str) -> set[Beacon | BranchesBox | Execution]:
        return set(service.get_filtered_queryset(FilterParams(factory.get("/", {"mine": mine, "incl_blocks": block}))))

    assert filtered(data.mine.title, data.block.title) == {expected}
    assert filtered("Несуществующая шахта", data.block.title) == set()
    assert filtered(data.mine.title, "Все уклонные блоки") == {expected, other}
    assert filtered("Все шахты", "Все уклонные блоки") == {expected, other}


@pytest.mark.django_db
@pytest.mark.parametrize("route", ["project_equipment", "project_cable"])
def test_project_redirect_encodes_titles(route: str, client: Client, report_data: ReportData) -> None:
    data = report_data
    data.mine.title = "Шахта & + # ="
    data.mine.save()
    execution = create_report_record(
        "equipment" if route == "project_equipment" else "cable", data, data.block, "PROJECT"
    )
    expected = execution.equipment_install if route == "project_equipment" else execution.cable_magazine
    redirect = client.post(
        reverse(f"mfss:{route}"), {"number_mines": data.mine.title, "subsystems": data.subsystem.title}
    )
    assert redirect.status_code == 302
    assert parse_qs(urlsplit(redirect.url).query) == {"mine": [data.mine.title], "subsystem": [data.subsystem.title]}
    response = client.get(redirect.url)
    assert response.status_code == 200
    assert list(response.context[f"{route}_list"]) == [expected]
    assert "PROJECT" in response.content.decode()
    assert "error_message" not in response.context


@pytest.mark.django_db
@pytest.mark.parametrize("selected", ["equipment", "cable", None])
def test_visual_omits_missing_filters(selected: str | None, client: Client, report_data: ReportData) -> None:
    data = report_data
    equipment_visual = Visual.objects.create(
        number_mine=data.mine, equipment=data.equipment, file_pdf="test-equipment.pdf"
    )
    cable_visual = Visual.objects.create(number_mine=data.mine, cable=data.cable, file_pdf="test-cable.pdf")
    other = NumberMine.objects.create(title="Нефтешахта №2")
    Visual.objects.create(number_mine=other, equipment=data.equipment, file_pdf="other.pdf")
    payload = {"number_mine": data.mine.pk}
    if selected:
        payload[selected] = getattr(data, selected).pk
    redirect = client.post(reverse("mfss:visual"), payload)
    assert redirect.status_code == 302
    query = parse_qs(urlsplit(redirect.url).query)
    expected_query = {"mine": [data.mine.title]}
    if selected:
        expected_query[selected] = [getattr(data, selected).title]
    assert query == expected_query
    response = client.get(redirect.url)
    expected = (
        {equipment_visual, cable_visual}
        if selected is None
        else {equipment_visual if selected == "equipment" else cable_visual}
    )
    assert response.status_code == 200
    assert set(response.context["visual_list"]) == expected
    assert "error_message" not in response.context


@pytest.mark.parametrize(
    "params",
    [
        (),
        (("mine", None),),
        (("mine", ""),),
        (("mine", "Шахта & + # ="), ("incl_blocks", "12 (НШ-1) & + # ="), ("cable", None)),
    ],
)
def test_filter_url_round_trip(params: Sequence[tuple[str, str | None]]) -> None:
    from infoMFSS.filter_urls import build_filter_url

    url = build_filter_url("mfss:beacon", params)
    assert urlsplit(url).path == reverse("mfss:beacon")
    assert parse_qs(urlsplit(url).query, keep_blank_values=True) == {
        key: [value] for key, value in params if value is not None
    }
    if not any(value is not None for _, value in params):
        assert url == reverse("mfss:beacon")


@pytest.mark.django_db
@pytest.mark.parametrize("route", ["beacon", "box", "equipment", "cable", "project_equipment", "project_cable"])
def test_report_query_count_does_not_grow_with_rows(route: str, client: Client, report_data: ReportData) -> None:
    data = report_data
    record_route = {"project_equipment": "equipment", "project_cable": "cable"}.get(route, route)
    create_report_record(record_route, data, data.block, "ONE")
    params = {"mine": data.mine.title, "incl_blocks": "Все уклонные блоки"}
    with CaptureQueriesContext(connection) as small:
        response = client.get(reverse(f"mfss:{route}"), params)
        assert response.status_code == 200
    for index in range(4):
        block = InclinedBlocks.objects.create(title=f"Block {index}", number_mine=data.mine)
        create_report_record(record_route, data, block, f"MORE-{index}")
    with CaptureQueriesContext(connection) as large:
        response = client.get(reverse(f"mfss:{route}"), params)
        assert response.status_code == 200
        assert "error_message" not in response.context
    assert len(large) == len(small)


@pytest.mark.django_db
@pytest.mark.parametrize("relation", ["plain", "point_phone", "branches_box"])
def test_project_equipment_linked_locations_have_constant_queries(
    relation: str, client: Client, report_data: ReportData
) -> None:
    data = report_data
    Subsystem.objects.create(title="АТС")

    def create_installation(index: int) -> EquipmentInstallation:
        tunnel = Tunnel.objects.create(
            title=f"LOCATION-TUNNEL-{index}", number_mine=data.mine, inclined_blocks=data.block
        )
        installation = EquipmentInstallation(
            title=data.equipment,
            name=f"INSTALLATION-{index}",
            number_mine=data.mine,
            inclined_blocks=data.block,
            tunnel=tunnel,
            subsystem=data.subsystem,
        )
        if relation == "point_phone":
            installation.point_phone = PointPhone.objects.create(
                title=f"PHONE-{index}",
                subscriber_number=str(9000 + index),
                number_mine=data.mine,
                inclined_blocks=data.block,
                tunnel=tunnel,
            )
        elif relation == "branches_box":
            installation.branches_box = BranchesBox.objects.create(
                title=f"BOX-{index}",
                number_mine=data.mine,
                inclined_blocks=data.block,
                tunnel=tunnel,
                subsystem=data.subsystem,
            )
        installation.save()
        assert installation.tunnel == tunnel
        assert installation.number_mine == data.mine
        return installation

    expected = [create_installation(0)]
    params = {"mine": data.mine.title}

    def render_expected() -> None:
        response = client.get(reverse("mfss:project_equipment"), params)
        assert response.status_code == 200
        assert "error_message" not in response.context
        assert set(response.context["project_equipment_list"]) == set(expected)
        html = response.content.decode()
        for index in range(len(expected)):
            assert f"LOCATION-TUNNEL-{index}" in html
            name = (
                f"PHONE-{index}"
                if relation == "point_phone"
                else (f"BOX-{index}" if relation == "branches_box" else f"INSTALLATION-{index}")
            )
            assert name in html
            if relation == "point_phone":
                assert str(9000 + index) in html

    with CaptureQueriesContext(connection) as small:
        render_expected()
    expected.extend(create_installation(index) for index in range(1, 5))
    with CaptureQueriesContext(connection) as large:
        render_expected()
    assert len(large) == len(small), f"{relation}: {len(small)} -> {len(large)} queries"
