from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

import pytest
from django.conf import settings
from django.shortcuts import resolve_url
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from infoMFSS.models import DailyNumbersMine, DateUpdate
from tests.factories import UserFactory

pytestmark = pytest.mark.django_db

REPORT_ROUTES = [
    "home",
    "equipment",
    "cable",
    "box",
    "equipment_file",
    "cable_file",
    "violations",
    "visual",
    "project_equipment",
    "project_cable",
    "quantity_equipment_cable",
    "beacon",
    "percents",
]


@pytest.mark.parametrize("route", REPORT_ROUTES)
def test_reports_require_authentication(route: str, client: Client) -> None:
    response = client.get(reverse(f"mfss:{route}"))
    assert response.status_code == 302
    assert response.url.startswith(f"{resolve_url(settings.LOGIN_URL)}?next=")


@pytest.mark.parametrize("route", REPORT_ROUTES)
def test_authenticated_reports_render_without_domain_errors(route: str, client: Client) -> None:
    user = UserFactory(is_active=True, is_activated=True)
    DateUpdate.objects.create(update=timezone.now())
    client.force_login(user)
    response = client.get(reverse(f"mfss:{route}"))
    assert response.status_code == 200
    assert response.context is not None
    assert "error_message" not in response.context
    if route == "home":
        assert response.context["numbers"].total == 0
    elif route not in {"quantity_equipment_cable"}:
        assert response.context["title"]


def test_home_prefers_latest_manual_snapshot(client: Client) -> None:
    client.force_login(UserFactory(is_active=True, is_activated=True))
    DailyNumbersMine.objects.create(nsh1=1, nsh2=2, nsh3=3, total=2)
    latest = DailyNumbersMine.objects.create(nsh1=20, nsh2=40, nsh3=60, total=40)
    response = client.get(reverse("mfss:home"))
    assert response.status_code == 200
    assert response.context["numbers"] == latest
    assert response.context["numbers"].total == 40


@pytest.mark.parametrize("route", ["equipment", "cable", "box", "beacon", "project_equipment", "project_cable"])
def test_report_post_redirect_preserves_selected_filters(route: str, client: Client) -> None:
    from infoMFSS.models import Cable, Equipment, InclinedBlocks, NumberMine, Subsystem

    mine = NumberMine.objects.create(title="Все шахты")
    Subsystem.objects.create(title="Все подсистемы")
    block = InclinedBlocks.objects.create(title="Все уклонные блоки", number_mine=mine)
    Equipment.objects.create(title="Все оборудование")
    Cable.objects.create(title="Все кабели")
    client.force_login(UserFactory(is_active=True, is_activated=True))
    response = client.post(
        reverse(f"mfss:{route}"),
        {
            "number_mines": "Все шахты",
            "subsystems": "Все подсистемы",
            "incl_blocks": "Все уклонные блоки",
            "equipment": "Все оборудование",
            "cable": "Все кабели",
        },
    )
    assert response.status_code == 302
    location = urlsplit(response.url)
    assert location.path == reverse(f"mfss:{route}")
    query = parse_qs(location.query)
    assert query["mine"] == ["Все шахты"]
    if route in {"project_equipment", "project_cable"}:
        assert query["subsystem"] == ["Все подсистемы"]
    else:
        assert query["incl_blocks"] == [block.title]
    followed = client.get(response.url)
    assert followed.status_code == 200
    assert "error_message" not in followed.context
