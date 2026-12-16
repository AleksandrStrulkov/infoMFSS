from __future__ import annotations

from datetime import date

import pytest
from django import forms

from infoMFSS import forms as domain_forms
from infoMFSS.models import (
    BranchesBox,
    Equipment,
    Execution,
    InclinedBlocks,
    NumberMine,
    PointPhone,
    Subsystem,
    Surface,
    Tunnel,
)

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    "form_class",
    [
        domain_forms.PercentForm,
        domain_forms.EquipmentForm,
        domain_forms.CableForm,
        domain_forms.BoxForm,
        domain_forms.BeaconForm,
    ],
)
@pytest.mark.parametrize(
    "data", [{}, {"number_mines": "unknown", "incl_blocks": "unknown"}, {"number_mines": "", "incl_blocks": ""}]
)
def test_missing_filter_choices_produce_field_errors_not_exceptions(
    form_class: type[forms.BaseForm],
    data: dict[str, str],
) -> None:
    form = form_class(data=data)
    assert not form.is_valid()
    assert {"number_mines", "incl_blocks"} <= set(form.errors)


@pytest.mark.parametrize("subscriber", [None, "", "x" * 50])
def test_missing_or_overlong_subscriber_is_a_field_error(subscriber: str | None) -> None:
    data = {} if subscriber is None else {"subscriber_number": subscriber}
    form = domain_forms.PointPhoneCreateForm(data=data)
    assert not form.is_valid()
    assert "subscriber_number" in form.errors
    assert not PointPhone.objects.exists()


@pytest.fixture
def form_topology() -> tuple:
    mine = NumberMine.objects.create(title="Нефтешахта №1")
    block = InclinedBlocks.objects.create(title="Блок", number_mine=mine)
    tunnel = Tunnel.objects.create(title="Штрек", number_mine=mine, inclined_blocks=block)
    subsystem = Subsystem.objects.create(title="АТС")
    equipment = Equipment.objects.create(title="Телефон", subsystem=subsystem)
    return mine, block, tunnel, subsystem, equipment


def test_filter_forms_use_titles_and_reject_wrong_blocks(form_topology: tuple) -> None:
    mine, block, _, subsystem, equipment = form_topology
    all_mines = NumberMine.objects.create(title="Все шахты")
    Subsystem.objects.create(title="Все подсистемы")
    InclinedBlocks.objects.create(title="Все уклонные блоки", number_mine=all_mines)
    wrong = InclinedBlocks.objects.create(title="Другой", number_mine=all_mines)
    for form_class in (
        domain_forms.PercentForm,
        domain_forms.EquipmentForm,
        domain_forms.CableForm,
        domain_forms.BoxForm,
    ):
        extra = {"equipment": equipment.title} if form_class is domain_forms.EquipmentForm else {}
        if form_class is domain_forms.CableForm:
            from infoMFSS.models import Cable

            extra = {"cable": Cable.objects.create(title="Все кабели").title}
        data = {"number_mines": mine.title, "subsystems": subsystem.title, "incl_blocks": block.title, **extra}
        form = form_class(data=data)
        assert form.is_valid(), form.errors
        assert form.cleaned_data["number_mines"] == mine
        data["incl_blocks"] = wrong.title
        invalid = form_class(data=data)
        assert not invalid.is_valid()
        assert "incl_blocks" in invalid.errors
    beacon = domain_forms.BeaconForm(data={"number_mines": mine.title, "incl_blocks": block.title})
    assert beacon.is_valid(), beacon.errors
    assert "subsystems" not in beacon.fields
    for form_class in (domain_forms.ProjectCableForm, domain_forms.ProjectEquipmentForm):
        form = form_class(data={"number_mines": mine.title, "subsystems": subsystem.title})
        assert form.is_valid(), form.errors
        assert "incl_blocks" not in form.fields


@pytest.mark.parametrize(
    "form_class,fields",
    [
        (domain_forms.EquipmentCreateForm, {"subsystem"}),
        (domain_forms.CableMagazineCreateForm, {"track_from", "track_to"}),
        (domain_forms.ViolationsCreateForm, {"date_act"}),
        (domain_forms.VisualCreateNewForm, {"number_mine", "subsystem", "file_pdf"}),
        (domain_forms.CreateEquipmentInstallationForm, {"title", "subsystem", "number_mine", "tunnel"}),
        (domain_forms.BranchesBoxCreateForm, {"subsystem", "tunnel"}),
        (domain_forms.VisualForm, {"number_mine"}),
        (domain_forms.QuantityEquipmentCableForm, {"equipment", "cable"}),
    ],
)
def test_required_domain_form_errors(form_class: type[forms.BaseForm], fields: set[str]) -> None:
    form = form_class(data={})
    assert not form.is_valid()
    assert fields <= set(form.errors)


def test_phone_form_checks_digits_and_tunnel_block(form_topology: tuple) -> None:
    mine, block, tunnel, _, _ = form_topology
    data = {
        "title": "ТА42",
        "number_mine": mine.pk,
        "tunnel": tunnel.pk,
        "inclined_blocks": block.pk,
        "subscriber_number": "12345",
        "serial_number": "123",
        "device_type": "Phone",
    }
    form = domain_forms.PointPhoneCreateForm(data=data)
    assert form.is_valid(), form.errors
    saved = form.save()
    assert saved.number_mine == mine and saved.tunnel == tunnel
    invalid = domain_forms.PointPhoneCreateForm(
        data={**data, "serial_number": "12A", "subscriber_number": "12A", "inclined_blocks": ""}
    )
    assert not invalid.is_valid()
    assert {"serial_number", "subscriber_number", "inclined_blocks"} <= set(invalid.errors)


def test_box_form_requires_numeric_serial_and_block_flag(form_topology: tuple) -> None:
    mine, block, tunnel, subsystem, _ = form_topology
    data = {
        "title": "КР42",
        "number_mine": mine.pk,
        "tunnel": tunnel.pk,
        "inclined_blocks": block.pk,
        "subsystem": subsystem.pk,
        "serial_number": "123",
        "ip_address": "10.0.0.1",
        "boolean_block": True,
    }
    form = domain_forms.BranchesBoxCreateForm(data=data)
    assert form.is_valid(), form.errors
    assert form.save().boolean_block
    invalid = domain_forms.BranchesBoxCreateForm(data={**data, "serial_number": "ABC", "boolean_block": False})
    assert not invalid.is_valid()
    assert {"serial_number", "boolean_block"} <= set(invalid.errors)


@pytest.mark.parametrize("relation", ["point_phone", "branches_box"])
def test_installation_form_prevents_manual_overrides_of_linked_location(form_topology: tuple, relation: str) -> None:
    mine, block, tunnel, subsystem, equipment = form_topology
    if relation == "point_phone":
        linked = PointPhone.objects.create(title="ТА42", subscriber_number="123", number_mine=mine, tunnel=tunnel)
    else:
        linked = BranchesBox.objects.create(title="КР42", number_mine=mine, tunnel=tunnel, subsystem=subsystem)
    data = {
        "title": equipment.pk,
        relation: linked.pk,
        "name": "override",
        "number_mine": mine.pk,
        "tunnel": tunnel.pk,
        "inclined_blocks": block.pk,
        "subsystem": subsystem.pk,
        "picket": "42",
        "serial_number": "ABC",
        "device_type": "override",
    }
    form = domain_forms.CreateEquipmentInstallationForm(data=data)
    assert not form.is_valid()
    assert {"name", "number_mine", "tunnel", "inclined_blocks", "picket", "serial_number", "device_type"} <= set(
        form.errors
    )


def test_execution_form_rejects_reverse_dates_and_formats_existing_dates() -> None:
    form = domain_forms.CreateExecutionForm(data={"date_start": "2026-12-02", "date_end": "2026-12-01"})
    assert not form.is_valid()
    assert "Дата завершения" in str(form.errors["date_end"])
    instance = Execution(date_start=date(2026, 12, 1), date_end=date(2026, 12, 2))
    edit = domain_forms.CreateExecutionForm(instance=instance)
    assert edit.initial["date_start"] == "01.12.2026"
    assert edit.initial["date_end"] == "02.12.2026"
    valid = domain_forms.CreateExecutionForm(data={"date_start": "2026-12-01", "date_end": "2026-12-02"})
    assert valid.is_valid(), valid.errors
    assert domain_forms.CreateDateUpdateForm().fields["update"].initial is not None


def test_manual_form_surface_sets_mine_and_limits_choices(form_topology: tuple) -> None:
    mine, _, _, subsystem, _ = form_topology
    surface = Surface.objects.create(mine=mine)
    form = domain_forms.PercentManualForm(data={"surface": surface.pk, "subsystems": subsystem.pk})
    assert form.is_valid(), form.errors
    assert form.cleaned_data["number_mines"] == mine
    invalid = domain_forms.PercentManualForm(data={"number_mines": "not-an-id"})
    assert not invalid.is_valid()
    assert "number_mines" in invalid.errors
