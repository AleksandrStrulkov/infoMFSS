from __future__ import annotations

from collections.abc import Sequence
from urllib.parse import urlencode

from django.urls import reverse


def build_filter_url(route: str, params: Sequence[tuple[str, str | None]]) -> str:
    """Build a report URL from explicit filter values, omitting only None."""
    query = urlencode([(key, value) for key, value in params if value is not None])
    path = reverse(route)
    return f"{path}?{query}" if query else path
