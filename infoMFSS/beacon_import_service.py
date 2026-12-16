from __future__ import annotations

from typing import cast

from django.db.models import CharField

from infoMFSS.models import InclinedBlocks, NumberMine, Tunnel


class BeaconImportError(ValueError):
    """A row cannot be imported without losing or misassigning its location."""


def resolve_mine(title: str) -> NumberMine:
    """Resolve and lock the mine before any other row-level database work."""
    if not title or title.casefold() == "Все шахты".casefold():
        raise BeaconImportError("Шахта обязательна; «Все шахты» недопустима")
    matches = list(NumberMine.objects.select_for_update().filter(title__iexact=title).order_by("pk")[:2])
    if not matches:
        raise BeaconImportError(f"Шахта «{title}» не найдена")
    if len(matches) != 1:
        raise BeaconImportError(f"Шахта «{title}» неоднозначна")
    return matches[0]


def resolve_block(title: str, mine: NumberMine) -> InclinedBlocks | None:
    """Resolve an optional block strictly within the locked mine."""
    if not title:
        return None
    matches = list(
        InclinedBlocks.objects.filter(title__iexact=title, number_mine=mine).select_related("number_mine")[:2]
    )
    if not matches:
        raise BeaconImportError(f"Уклонный блок «{title}» не найден в указанной шахте")
    if len(matches) != 1:
        raise BeaconImportError(f"Уклонный блок «{title}» неоднозначен")
    return matches[0]


def resolve_tunnel(title: str, mine: NumberMine, block: InclinedBlocks | None) -> Tunnel | None:
    """Reuse an exact match or create a tunnel under the caller's mine lock."""
    if not title:
        return None
    title_limit = cast(CharField, Tunnel._meta.get_field("title")).max_length
    if title_limit is None:
        raise RuntimeError("Tunnel.title must define max_length")
    if len(title) > title_limit:
        raise BeaconImportError(f"Название выработки длиннее {title_limit} символов")
    candidates = Tunnel.objects.filter(number_mine=mine, title__iexact=title)
    if block is not None:
        candidates = candidates.filter(inclined_blocks=block)
    matches = list(candidates[:2])
    if len(matches) > 1:
        raise BeaconImportError(f"Выработка «{title}» неоднозначна для указанной шахты; укажите уклонный блок")
    if matches:
        return matches[0]
    name_slag = f"{title} {block} " if block is not None else f"{title} {mine}"
    slag_limit = cast(CharField, Tunnel._meta.get_field("name_slag")).max_length
    if slag_limit is None:
        raise RuntimeError("Tunnel.name_slag must define max_length")
    if len(name_slag) > slag_limit:
        raise BeaconImportError(f"Генерируемое name_slag выработки длиннее {slag_limit} символов")
    return Tunnel.objects.create(title=title, number_mine=mine, inclined_blocks=block)
