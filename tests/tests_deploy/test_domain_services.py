from __future__ import annotations

import pytest
from django.core.exceptions import ValidationError
from django.test import RequestFactory

from infoMFSS.models import (
    Cable,
    CableMagazine,
    DateUpdate,
    Equipment,
    EquipmentInstallation,
    Execution,
    InclinedBlocks,
    ManualPercentage,
    NumberMine,
    Subsystem,
    Surface,
    Unit,
    Visual,
)
from infoMFSS.params import FilterParams
from infoMFSS.services import (
    EquipmentFilterService,
    PercentManualService,
    PercentService,
    ProjectEquipmentFilterService,
    QuantityEqCabFilterService,
    VisualFilterService,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def execution_records() -> tuple:
    mine = NumberMine.objects.create(title="Нефтешахта №1")
    other_mine = NumberMine.objects.create(title="Нефтешахта №2")
    block = InclinedBlocks.objects.create(title="Блок", number_mine=mine)
    subsystem = Subsystem.objects.create(title="АТС")
    equipment = Equipment.objects.create(title="Телефон", subsystem=subsystem)
    installations = [
        EquipmentInstallation.objects.create(
            title=equipment,
            name=f"ТА-{index}",
            number_mine=record_mine,
            inclined_blocks=block if record_mine == mine else None,
            subsystem=subsystem,
        )
        for index, record_mine in enumerate([mine, mine, other_mine])
    ]
    executions = [
        Execution.objects.create(equipment_install=item, execution_bool=index != 1)
        for index, item in enumerate(installations)
    ]
    cable = Cable.objects.create(title="Кабель", device_type="UTP")
    magazine = CableMagazine.objects.create(
        cable=cable,
        subsystem=subsystem,
        number_mine=mine,
        inclined_blocks=block,
        distance=25,
        unit=Unit.objects.create(title="м."),
    )
    cable_execution = Execution.objects.create(cable_magazine=magazine, execution_bool=True)
    return mine, other_mine, block, subsystem, equipment, installations, executions, cable, magazine, cable_execution


def test_percent_counts_both_domains_and_intersects_filters(execution_records: tuple) -> None:
    mine, _, block, subsystem, *_ = execution_records
    assert PercentService.calculate_percent() == {"total_count": 4, "true_count": 3, "percent": 75}
    assert PercentService.calculate_percent(mine.title) == {"total_count": 3, "true_count": 2, "percent": 66}
    assert PercentService.calculate_percent(mine.title, subsystem.title, block.title) == {
        "total_count": 3,
        "true_count": 2,
        "percent": 66,
    }
    assert PercentService.calculate_percent(subsystem="missing") == {"total_count": 0, "true_count": 0, "percent": 0}
    assert PercentService.calculate_percent(incl_blocks="missing")["total_count"] == 0


def test_quantity_counts_only_completed_and_sums_cables(execution_records: tuple) -> None:
    mine, _, _, _, equipment, *_ = execution_records
    assert QuantityEqCabFilterService.calculate_quantity() == {"quantity": 3, "total_length": 25}
    assert QuantityEqCabFilterService.calculate_quantity(equipment=equipment.title, mine=mine.title) == {
        "quantity": 1,
        "total_length": 0,
    }
    assert QuantityEqCabFilterService.calculate_quantity(cable="UTP", mine=mine.title) == {
        "quantity": 1,
        "total_length": 25,
    }
    assert QuantityEqCabFilterService.calculate_quantity(cable="missing") == {"quantity": 0, "total_length": 0}


def test_filter_services_do_not_expose_unsubmitted_results(execution_records: tuple) -> None:
    mine, _, block, subsystem, equipment, installations, executions, *_ = execution_records
    request_factory = RequestFactory()
    assert not EquipmentFilterService.get_filtered_queryset(FilterParams(request_factory.get("/"))).exists()
    params = FilterParams(
        request_factory.get(
            "/",
            {
                "mine": mine.title,
                "subsystem": subsystem.title,
                "incl_blocks": block.title,
                "equipment": equipment.title,
            },
        )
    )
    assert list(EquipmentFilterService.get_filtered_queryset(params)) == [executions[0]]
    assert list(ProjectEquipmentFilterService.get_filtered_queryset(params)) == installations[:2]
    assert params.is_form_submitted
    assert params.get("unknown", "fallback") == "fallback"


def test_visual_filter_or_combines_catalogs_and_restricts_mine(execution_records: tuple) -> None:
    mine, other, _, _, equipment, _, _, cable, *_ = execution_records
    equipment_visual = Visual.objects.create(number_mine=mine, equipment=equipment)
    cable_visual = Visual.objects.create(number_mine=mine, cable=cable)
    Visual.objects.create(number_mine=other, equipment=equipment)
    request_factory = RequestFactory()
    assert not VisualFilterService.get_filtered_queryset(FilterParams(request_factory.get("/"))).exists()
    params = FilterParams(
        request_factory.get("/", {"mine": mine.title, "equipment": equipment.title, "cable": cable.title})
    )
    assert set(VisualFilterService.get_filtered_queryset(params)) == {equipment_visual, cable_visual}
    params = FilterParams(request_factory.get("/", {"mine": mine.title, "equipment": equipment.title}))
    assert list(VisualFilterService.get_filtered_queryset(params)) == [equipment_visual]
    params = FilterParams(request_factory.get("/", {"cable": cable.title}))
    assert list(VisualFilterService.get_filtered_queryset(params)) == [cable_visual]


def test_reference_options_exclude_sentinels_and_latest_date_is_reused(execution_records: tuple) -> None:
    mine, other, block, subsystem, equipment, _, _, cable, *_ = execution_records
    NumberMine.objects.create(title="Все шахты")
    InclinedBlocks.objects.create(title="Все уклонные блоки", number_mine=mine)
    Subsystem.objects.create(title="Все подсистемы")
    Equipment.objects.create(title="Все оборудование")
    Cable.objects.create(title="Все кабели")
    expected = {"mines": [mine.title, other.title], "subsystems": [subsystem.title], "incl_blocks": [block.title]}
    assert PercentService.get_mines_subsystems_incl_blocks() == expected
    assert PercentManualService.get_mines_subsystems_incl_blocks() == expected
    assert QuantityEqCabFilterService.get_mines_subsystems_incl_blocks() == {
        "mines": [mine.title, other.title],
        "equipment": [equipment.title],
        "cable": [cable.title],
    }
    first = PercentService.get_latest_update()
    assert DateUpdate.objects.count() == 1
    assert PercentService.get_latest_update() == first
    assert PercentManualService.get_latest_update() == first
    assert QuantityEqCabFilterService.get_latest_update() == first
    DateUpdate.objects.all().delete()
    assert PercentManualService.get_latest_update().pk is not None


def test_manual_percent_surface_mine_and_block_branches(execution_records: tuple) -> None:
    mine, other, block, subsystem, *_ = execution_records
    surface = Surface.objects.create(mine=mine)
    ManualPercentage.objects.create(mine=mine, subsystem=subsystem, percent=20)
    ManualPercentage.objects.create(mine=mine, inclined_block=block, subsystem=subsystem, percent=80)
    ManualPercentage.objects.create(mine=other, subsystem=subsystem, percent=50)
    ManualPercentage.objects.create(surface=surface, subsystem=subsystem, percent=90)
    assert PercentManualService.calculate_percent() == 60
    assert PercentManualService.calculate_percent(mine=mine.title) == 50
    assert PercentManualService.calculate_percent(mine=mine.title, inclined_block=block.title) == 80
    assert PercentManualService.calculate_percent(mine=mine.title, inclined_block="Отсутствует") == 20
    assert PercentManualService.calculate_percent(surface=surface) == 90
    assert PercentManualService.calculate_percent(mine=mine.title, surface=surface, subsystem=subsystem.title) == 70
    assert PercentManualService.calculate_percent(subsystem="missing") == 0
    assert PercentManualService.calculate_percent(mine="missing") == 0
    for values in ({}, {"mine": mine, "surface": surface}):
        with pytest.raises(ValidationError):
            ManualPercentage(subsystem=subsystem, percent=10, **values).clean()
    valid = ManualPercentage(mine=mine, subsystem=subsystem, percent=10)
    valid.clean()
    assert "10%" in str(valid)
    assert "НШ-1" in str(surface)
