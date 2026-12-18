from __future__ import annotations

import json
import logging
import math
import unicodedata
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Protocol, cast

from django.contrib.auth.models import AnonymousUser
from django.db import IntegrityError, transaction

from infoMFSS.models import PowerCircuitSchema
from infoMFSS.power_circuit import MAX_SCHEMA_BYTES, SchemaEntry
from users.models import User

type JSONValue = None | bool | int | float | str | list[JSONValue] | dict[str, JSONValue]

logger = logging.getLogger(__name__)
MAX_METADATA_LENGTH = 200
MAX_LABEL_LENGTH = 500
MAX_DEVICES = 500
MAX_CONNECTIONS = 500
MAX_LOCATIONS = 100
MAX_JSON_DEPTH = 100
UNIQUE_CONSTRAINT = "power_circuit_mine_name_unique"


def can_upload_schema(user: User | AnonymousUser) -> bool:
    """The same active-superuser policy applies to every upload entry point."""
    return bool(user.is_authenticated and user.is_active and user.is_superuser)


class UploadStream(Protocol):
    @property
    def name(self) -> str | None: ...

    @property
    def size(self) -> int | None: ...

    def read(self, size: int = -1, /) -> bytes: ...


@dataclass(frozen=True)
class ValidatedSchema:
    name: str
    mine: str
    payload: dict[str, JSONValue]


class InvalidSchemaError(Exception):
    """The submitted file is not a supported topology."""


class FileTooLargeError(Exception):
    """The upload exceeds the bounded file size."""


class SchemaExistsError(Exception):
    """A database schema already has these metadata."""


class SchemaNotFoundError(Exception):
    """No database schema exists for the requested identifier."""


def _unique_object(pairs: list[tuple[str, JSONValue]]) -> dict[str, JSONValue]:
    result: dict[str, JSONValue] = {}
    for key, value in pairs:
        if key in result:
            raise InvalidSchemaError("Повторяющиеся ключи JSON недопустимы.")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise InvalidSchemaError("NaN и Infinity недопустимы в JSON.")


def _text(value: JSONValue, maximum: int, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise InvalidSchemaError("Подписи должны быть строками.")
    if len(value) > maximum or (not allow_empty and not value.strip()):
        raise InvalidSchemaError("Пустая или слишком длинная подпись.")
    return value.strip()


def _validate_json_values(payload: dict[str, JSONValue]) -> None:
    # PostgreSQL JSONB cannot store NUL/unpaired surrogates or non-finite floats.
    pending: list[tuple[JSONValue, int]] = [(payload, 0)]
    while pending:
        value, depth = pending.pop()
        if depth > MAX_JSON_DEPTH:
            raise InvalidSchemaError("Слишком большая вложенность JSON.")
        if isinstance(value, str) and any(ord(char) == 0 or 0xD800 <= ord(char) <= 0xDFFF for char in value):
            raise InvalidSchemaError("Недопустимые символы Unicode в JSON.")
        if isinstance(value, float) and not math.isfinite(value):
            raise InvalidSchemaError("Число вне допустимого диапазона JSON.")
        if isinstance(value, dict):
            pending.extend((key, depth + 1) for key in value)
            pending.extend((child, depth + 1) for child in value.values())
        elif isinstance(value, list):
            pending.extend((child, depth + 1) for child in value)


def _location_nodes(payload: dict[str, JSONValue]) -> set[str]:
    locations = payload.get("locations", {})
    if not isinstance(locations, dict) or len(locations) > MAX_LOCATIONS:
        raise InvalidSchemaError("locations должен быть объектом не более чем из 100 локаций.")
    nodes: set[str] = set()
    for location, devices in locations.items():
        _text(location, MAX_LABEL_LENGTH)
        if not isinstance(devices, list):
            raise InvalidSchemaError("Устройства локации должны быть массивом строк.")
        nodes.update(_text(device, MAX_LABEL_LENGTH) for device in devices)
    return nodes


def _connection_nodes(connection: JSONValue) -> tuple[set[str], int]:
    if not isinstance(connection, dict):
        raise InvalidSchemaError("Связь должна быть объектом.")
    source = _text(connection.get("from"), MAX_LABEL_LENGTH)
    target = connection.get("to")
    targets = target if isinstance(target, list) else [target]
    if not targets:
        raise InvalidSchemaError("Связь должна содержать адресата.")
    nodes = {_text(item, MAX_LABEL_LENGTH) for item in targets}
    nodes.add(source)
    if "cable" in connection:
        _text(connection["cable"], MAX_LABEL_LENGTH, allow_empty=True)
    return nodes, len(targets)


def _validate_graph(payload: dict[str, JSONValue]) -> None:
    nodes = _location_nodes(payload)
    edge_count = 0
    for key, connections in payload.items():
        if not key.lower().startswith("connections"):
            continue
        if not isinstance(connections, list):
            raise InvalidSchemaError("connections должен быть массивом связей.")
        for connection in connections:
            extra_nodes, count = _connection_nodes(connection)
            nodes.update(extra_nodes)
            edge_count += count
            if edge_count > MAX_CONNECTIONS:
                raise InvalidSchemaError("Допускается не более 500 связей.")
    if not nodes or len(nodes) > MAX_DEVICES:
        raise InvalidSchemaError("Схема должна содержать от 1 до 500 устройств.")


def _upload_name(filename: str) -> str:
    basename = PurePosixPath(filename.replace("\\", "/")).name
    if not basename.lower().endswith(".json"):
        raise InvalidSchemaError("Выберите файл с расширением .json.")
    name = basename[:-5].strip()
    if not name or len(name) > MAX_METADATA_LENGTH:
        raise InvalidSchemaError("Имя схемы должно содержать от 1 до 200 символов.")
    if any(char in "/\\" or unicodedata.category(char) == "Cc" for char in name):
        raise InvalidSchemaError("Недопустимые символы в имени схемы.")
    return name


def validate_upload(upload: UploadStream) -> ValidatedSchema:
    """Read at most limit + 1 bytes and validate without changing JSON values."""
    if upload.size is not None and upload.size > MAX_SCHEMA_BYTES:
        raise FileTooLargeError
    raw = upload.read(MAX_SCHEMA_BYTES + 1)
    if len(raw) > MAX_SCHEMA_BYTES:
        raise FileTooLargeError
    name = _upload_name(upload.name or "")
    try:
        parsed: object = json.loads(
            raw.decode("utf-8-sig"), object_pairs_hook=_unique_object, parse_constant=_reject_constant
        )
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise InvalidSchemaError("Файл должен содержать корректный JSON в UTF-8.") from error
    if not isinstance(parsed, dict):
        raise InvalidSchemaError("Верхний уровень JSON должен быть объектом.")
    payload = cast("dict[str, JSONValue]", parsed)
    _validate_json_values(payload)
    mine_value = payload.get("mine")
    if not isinstance(mine_value, str):
        raise InvalidSchemaError("Укажите непустую строку mine.")
    mine = _text(mine_value.strip(), MAX_METADATA_LENGTH)
    _validate_graph(payload)
    return ValidatedSchema(name=name, mine=mine, payload=payload)


def _is_unique_conflict(error: IntegrityError) -> bool:
    cause = error.__cause__
    diagnostic = getattr(cause, "diag", None)
    if getattr(diagnostic, "constraint_name", None) == UNIQUE_CONSTRAINT:
        return True
    # SQLite exposes columns rather than a named constraint.
    return str(error) == (
        "UNIQUE constraint failed: infoMFSS_powercircuitschema.mine, infoMFSS_powercircuitschema.name"
    )


def create_schema(schema: ValidatedSchema, uploaded_by_id: int) -> SchemaEntry:
    """Atomically create, never overwrite; only the specific uniqueness conflict is expected."""
    try:
        with transaction.atomic():
            record = PowerCircuitSchema.objects.create(
                name=schema.name, mine=schema.mine, payload=schema.payload, uploaded_by_id=uploaded_by_id
            )
    except IntegrityError as error:
        if _is_unique_conflict(error):
            raise SchemaExistsError from error
        raise
    logger.info("power_circuit_schema_created", extra={"schema_id": record.pk, "user_id": uploaded_by_id})
    return SchemaEntry(id=f"db/{record.pk}", mine=record.mine, name=record.name)


def list_database_schemas() -> list[SchemaEntry]:
    """Select only metadata, without loading topology or related users."""
    return [
        SchemaEntry(id=f"db/{pk}", mine=mine, name=name)
        for pk, mine, name in PowerCircuitSchema.objects.values_list("pk", "mine", "name")
    ]


def read_database_schema(pk: int) -> ValidatedSchema:
    """Fetch a single saved topology with no related-object queries."""
    try:
        record = PowerCircuitSchema.objects.get(pk=pk)
    except PowerCircuitSchema.DoesNotExist as error:
        raise SchemaNotFoundError from error
    return ValidatedSchema(name=record.name, mine=record.mine, payload=record.payload)
