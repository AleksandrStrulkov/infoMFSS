from __future__ import annotations

import io
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from typing import cast
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, connection, connections
from django.test import Client, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from infoMFSS.models import PowerCircuitSchema
from infoMFSS.power_circuit import MAX_SCHEMA_BYTES
from infoMFSS.power_circuit_upload import (
    FileTooLargeError,
    InvalidSchemaError,
    SchemaExistsError,
    create_schema,
    list_database_schemas,
    read_database_schema,
    validate_upload,
)
from users.models import User

UPLOAD_URL = "/power-circuit/schemas/upload/"
PAYLOAD = {"mine": " Шахта 1 ", "locations": {"Депо": ["Устройство"]}, "extra": {"keep": [1, True, None]}}


def uploaded(content: bytes | None = None, name: str = "sample.json") -> SimpleUploadedFile:
    return SimpleUploadedFile(name, content if content is not None else json.dumps(PAYLOAD).encode(), "text/plain")


@pytest.fixture
def super_client(db: object) -> Client:
    user = get_user_model().objects.create(email="upload-super@example.test", is_superuser=True)
    client = Client()
    client.force_login(user)
    return client


@pytest.mark.django_db
def test_upload_persists_and_second_session_reads(super_client: Client, tmp_path: Path) -> None:
    response = super_client.post(UPLOAD_URL, {"file": uploaded()})
    assert response.status_code == 201
    record = PowerCircuitSchema.objects.get()
    assert record.mine == "Шахта 1"
    assert record.name == "sample"
    assert record.payload == PAYLOAD
    assert record.uploaded_by_id is not None
    entry = {"id": f"db/{record.pk}", "mine": "Шахта 1", "name": "sample"}
    assert response.json() == {"schema": entry}
    assert response["Location"] == reverse("mfss:power_circuit_db_schema", kwargs={"pk": record.pk})
    assert response["Cache-Control"] == "private, no-store"
    viewer = get_user_model().objects.create(email="upload-reader@example.test")
    client = Client()
    client.force_login(viewer)
    assert client.get(response["Location"]).json() == PAYLOAD
    with override_settings(POWERCIRCUITSCHEMASDIR=tmp_path / "missing"):
        assert client.get(reverse("mfss:power_circuit_schemas")).json() == {"schemas": [entry]}


@pytest.mark.django_db
@pytest.mark.parametrize("kind", ["ordinary", "staff", "permissions", "inactive"])
def test_upload_permission_policy(kind: str) -> None:
    user = get_user_model().objects.create(
        email=f"{kind}@example.test",
        is_staff=kind == "staff",
        is_active=kind != "inactive",
        is_superuser=kind == "inactive",
    )
    if kind == "permissions":
        cast("User", user).user_permissions.add(
            *Permission.objects.filter(codename__in=["add_equipment", "change_equipment", "add_powercircuitschema"])
        )
    client = Client()
    client.force_login(user)
    response = client.post(UPLOAD_URL, {"file": uploaded()})
    assert response.status_code == (302 if kind == "inactive" else 403)
    assert response["Cache-Control"] == "private, no-store"
    if kind != "inactive":
        assert response.json()["error"]["code"] == "permission_denied"
        page = client.get(reverse("mfss:power_circuit"))
        assert b'data-can-upload="false"' in page.content
    assert not PowerCircuitSchema.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize("session_csrf", [False, True])
def test_csrf_token_from_template_and_rejections(session_csrf: bool) -> None:
    user = get_user_model().objects.create(email="csrf-upload@example.test", is_superuser=True)
    client = Client(enforce_csrf_checks=True)
    client.force_login(user)
    with override_settings(CSRF_USE_SESSIONS=session_csrf, CSRF_COOKIE_HTTPONLY=True):
        page = client.get(reverse("mfss:power_circuit"))
        assert b'data-can-upload="true"' in page.content
        token = page.content.decode().split('data-csrf-token="')[1].split('"')[0]
        assert token and token != "NOTPROVIDED"
        assert client.post(UPLOAD_URL, {"file": uploaded()}).status_code == 403
        assert client.post(UPLOAD_URL, {"file": uploaded()}, HTTP_X_CSRFTOKEN="bad").status_code == 403
        assert client.post(UPLOAD_URL, {"file": uploaded()}, HTTP_X_CSRFTOKEN=token).status_code == 201


@pytest.mark.django_db
def test_guest_methods_and_missing_db_schema(super_client: Client) -> None:
    guest = Client()
    for url in [UPLOAD_URL, "/power-circuit/schemas/db/999/"]:
        response = guest.get(url)
        assert response.status_code == 302
        assert response["Cache-Control"] == "private, no-store"
    for method in ["get", "put", "patch", "delete", "head", "options"]:
        response = getattr(super_client, method)(UPLOAD_URL)
        assert response.status_code == 405
        assert response["Cache-Control"] == "private, no-store"
    with patch("infoMFSS.power_circuit_views.read_schema", side_effect=AssertionError("filesystem accessed")):
        response = super_client.get("/power-circuit/schemas/db/999/")
        assert response.status_code == 404
        assert response["Cache-Control"] == "private, no-store"
    assert super_client.post("/power-circuit/schemas/db/999/").status_code == 405


@pytest.mark.django_db
@pytest.mark.parametrize(
    "files", [{}, {"other": uploaded()}, {"file": [uploaded(), uploaded()]}, {"file": uploaded(), "extra": uploaded()}]
)
def test_exactly_one_file_required(super_client: Client, files: dict[str, object]) -> None:
    response = super_client.post(UPLOAD_URL, files)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_schema"
    assert not PowerCircuitSchema.objects.exists()


@pytest.mark.parametrize(
    "raw",
    [
        b"{",
        b"[]",
        b"null",
        b'{"mine":"x","mine":"y"}',
        b'{"a":NaN}',
        b'{"a":Infinity}',
        b'{"a":-Infinity}',
        b"\xff",
        b"\xff\xfe{\x00}\x00",
        b'{"a":1e999}',
        b'{"a":"\\u0000"}',
        b'{"a":"\\ud800"}',
        b"[" * 2000 + b"]" * 2000,
    ],
)
def test_invalid_json_is_rejected(raw: bytes) -> None:
    with pytest.raises(InvalidSchemaError):
        validate_upload(uploaded(raw))


def test_excessive_integer_digits_is_invalid_json() -> None:
    raw = b'{"number":' + b"9" * 5000 + b"}"
    with pytest.raises(InvalidSchemaError):
        validate_upload(uploaded(raw))


@pytest.mark.django_db
def test_invalid_and_oversized_upload_errors_do_not_create_rows(super_client: Client) -> None:
    for raw, status, code in [
        (b"[]", 400, "invalid_schema"),
        (b" " * (MAX_SCHEMA_BYTES + 1), 413, "file_too_large"),
    ]:
        response = super_client.post(UPLOAD_URL, {"file": uploaded(raw)})
        assert response.status_code == status
        assert response.json()["error"]["code"] == code
        assert response["Cache-Control"] == "private, no-store"
    assert not PowerCircuitSchema.objects.exists()


@pytest.mark.parametrize("name", ["plain", "file.txt", ".json", " .json", "a\nb.json", "x" * 201 + ".json"])
def test_invalid_names(name: str) -> None:
    class NamedStream(io.BytesIO):
        size = 1

    stream = NamedStream(json.dumps(PAYLOAD).encode())
    stream.name = name
    with pytest.raises(InvalidSchemaError):
        validate_upload(stream)


def test_valid_bom_uppercase_name_metadata_and_preserved_payload() -> None:
    payload = {**PAYLOAD, "mine": " x ", "locations": {"<script>": ["%%{init:bad}%%", "javascript:alert(1)"]}}
    schema = validate_upload(uploaded(b"\xef\xbb\xbf" + json.dumps(payload).encode(), "  name .JSON"))
    assert schema.name == "name"
    assert schema.mine == "x"
    assert schema.payload == payload


def test_bounded_read_and_exact_size() -> None:
    raw = json.dumps(PAYLOAD).encode()
    exact = raw + b" " * (MAX_SCHEMA_BYTES - len(raw))
    assert validate_upload(uploaded(exact)).payload == PAYLOAD
    with pytest.raises(FileTooLargeError):
        validate_upload(uploaded(exact + b" "))

    class BoundedStream(io.BytesIO):
        name = "sample.json"
        size = 0

        def read(self, size: int = -1) -> bytes:
            assert size == MAX_SCHEMA_BYTES + 1
            return super().read(size)

    with pytest.raises(FileTooLargeError):
        validate_upload(BoundedStream(exact + b" "))


@pytest.mark.parametrize(
    "change",
    [
        {"mine": None},
        {"mine": " "},
        {"mine": "x" * 201},
        {"locations": None},
        {"locations": []},
        {"locations": {"": ["x"]}},
        {"locations": {"x": None}},
        {"locations": {"x": [None]}},
        {"locations": {"x": [1]}},
        {"locations": {"x": [{}]}},
        {"locations": {"x": [" "]}},
        {"locations": {"x": ["a" * 501]}},
        {"connections_extra": None},
        {"CONNECTIONS_x": {}},
        {"connections": [None]},
        {"connections": [{"from": "x", "to": []}]},
        {"connections": [{"from": "x", "to": None}]},
        {"connections": [{"from": "", "to": "y"}]},
        {"connections": [{"from": "x", "to": ["y", 1]}]},
        {"connections": [{"from": "x", "to": "y", "cable": None}]},
        {"connections": [{"from": "x", "to": "y", "cable": "a" * 501}]},
    ],
)
def test_graph_validation_rejects_invalid_types(change: dict[str, object]) -> None:
    with pytest.raises(InvalidSchemaError):
        validate_upload(uploaded(json.dumps({**PAYLOAD, **change}).encode()))


@pytest.mark.parametrize("payload", [{}, {"mine": "x"}, {"mine": "x", "locations": {}}])
def test_empty_graph_rejected(payload: dict[str, object]) -> None:
    with pytest.raises(InvalidSchemaError):
        validate_upload(uploaded(json.dumps(payload).encode()))


@pytest.mark.parametrize("count", [500, 501])
def test_device_boundaries(count: int) -> None:
    payload = {"mine": "x", "locations": {"l": [str(i) for i in range(count)]}}
    if count == 501:
        with pytest.raises(InvalidSchemaError):
            validate_upload(uploaded(json.dumps(payload).encode()))
    else:
        assert validate_upload(uploaded(json.dumps(payload).encode())).payload == payload


@pytest.mark.parametrize("count", [500, 501])
def test_expanded_connection_boundaries(count: int) -> None:
    payload = {"mine": "x", "CONNECTIONS_main": [{"from": "x", "to": [" y "] * count, "cable": ""}]}
    if count == 501:
        with pytest.raises(InvalidSchemaError):
            validate_upload(uploaded(json.dumps(payload).encode()))
    else:
        assert validate_upload(uploaded(json.dumps(payload).encode())).payload == payload


@pytest.mark.parametrize("count", [100, 101])
def test_location_boundaries(count: int) -> None:
    payload = {"mine": "x", "locations": {str(i): ["x"] for i in range(count)}}
    if count == 101:
        with pytest.raises(InvalidSchemaError):
            validate_upload(uploaded(json.dumps(payload).encode()))
    else:
        assert validate_upload(uploaded(json.dumps(payload).encode())).payload == payload


@pytest.mark.django_db
def test_conflict_does_not_overwrite_and_other_integrity_error_is_not_conflict(super_client: Client) -> None:
    first = super_client.post(UPLOAD_URL, {"file": uploaded()})
    assert first.status_code == 201
    response = super_client.post(UPLOAD_URL, {"file": uploaded()})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "schema_exists"
    assert PowerCircuitSchema.objects.get().payload == PAYLOAD
    with patch("infoMFSS.power_circuit_upload.PowerCircuitSchema.objects.create", side_effect=IntegrityError("other")):
        response = super_client.post(UPLOAD_URL, {"file": uploaded()})
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "storage_error"
    assert response["Cache-Control"] == "private, no-store"
    assert "other" not in response.content.decode()


@pytest.mark.django_db
def test_database_constraint_handles_no_preflight_duplicate() -> None:
    user = get_user_model().objects.create(email="constraint@example.test")
    schema = validate_upload(uploaded())
    create_schema(schema, user.pk)
    with pytest.raises(SchemaExistsError):
        create_schema(schema, user.pk)
    with pytest.raises(IntegrityError):
        # A direct model insert also meets the database constraint.
        from django.db import transaction

        with transaction.atomic():
            PowerCircuitSchema.objects.create(mine=schema.mine, name=schema.name, payload={})


@pytest.mark.django_db
def test_catalog_only_selects_metadata_and_deterministic_sort(super_client: Client, tmp_path: Path) -> None:
    PowerCircuitSchema.objects.create(mine="A", name="z", payload=PAYLOAD)
    PowerCircuitSchema.objects.create(mine="A", name="a", payload=PAYLOAD)
    with CaptureQueriesContext(connection) as queries:
        assert len(list_database_schemas()) == 2
    assert len(queries) == 1
    assert "payload" not in queries[0]["sql"]
    assert "uploaded_by" not in queries[0]["sql"]
    directory = tmp_path / "mine_1"
    directory.mkdir()
    (directory / "a.json").write_text('{"mine":"A"}', encoding="utf-8")
    with override_settings(POWERCIRCUITSCHEMASDIR=tmp_path):
        entries = super_client.get(reverse("mfss:power_circuit_schemas")).json()["schemas"]
    assert len(entries) == 3
    assert entries == sorted(entries, key=lambda entry: (entry["mine"], entry["name"], entry["id"]))


@pytest.mark.django_db(transaction=True)
def test_concurrent_creates_have_one_winner() -> None:
    user = get_user_model().objects.create(email="concurrent-upload@example.test")
    user_id = user.pk
    schema = validate_upload(uploaded())
    barrier = Barrier(2)

    def competing_create() -> str:
        try:
            barrier.wait(timeout=10)
            create_schema(schema, user_id)
            return "created"
        except SchemaExistsError:
            return "exists"
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(competing_create) for _ in range(2)]
        outcomes = [future.result(timeout=20) for future in futures]
    assert sorted(outcomes) == ["created", "exists"]
    assert PowerCircuitSchema.objects.count() == 1
    assert PowerCircuitSchema.objects.get().payload == PAYLOAD


@pytest.mark.django_db
@pytest.mark.parametrize("kind", ["ordinary", "staff", "guest"])
def test_valid_csrf_does_not_bypass_upload_policy(kind: str) -> None:
    client = Client(enforce_csrf_checks=True)
    if kind == "guest":
        client.get(reverse("users:login"))
        token = client.cookies["csrftoken"].value
    else:
        user = get_user_model().objects.create(email=f"csrf-{kind}@example.test", is_staff=kind == "staff")
        client.force_login(user)
        page = client.get(reverse("mfss:power_circuit"))
        token = page.content.decode().split('data-csrf-token="')[1].split('"')[0]
    response = client.post(UPLOAD_URL, {"file": uploaded()}, HTTP_X_CSRFTOKEN=token)
    assert response.status_code == (302 if kind == "guest" else 403)
    assert response["Cache-Control"] == "private, no-store"
    if kind != "guest":
        assert response.json()["error"]["code"] == "permission_denied"
    assert not PowerCircuitSchema.objects.exists()


@pytest.mark.django_db
def test_database_read_single_query_and_inactive_reader_denied() -> None:
    record = PowerCircuitSchema.objects.create(mine="x", name="sample", payload=PAYLOAD)
    with CaptureQueriesContext(connection) as queries:
        assert read_database_schema(record.pk).payload == PAYLOAD
    assert len(queries) == 1
    user = get_user_model().objects.create(email="inactive-reader@example.test", is_active=False)
    client = Client()
    client.force_login(user)
    for url in [
        reverse("mfss:power_circuit"),
        reverse("mfss:power_circuit_schemas"),
        reverse("mfss:power_circuit_db_schema", kwargs={"pk": record.pk}),
    ]:
        assert client.get(url).status_code == 302


@pytest.mark.django_db
def test_case_sensitive_metadata_and_uploader_deletion_preserves_payload() -> None:
    user = get_user_model().objects.create(email="deleted-uploader@example.test")
    create_schema(validate_upload(uploaded(name="sample.json")), user.pk)
    create_schema(validate_upload(uploaded(name="Sample.json")), user.pk)
    changed_mine = json.dumps({**PAYLOAD, "mine": "шахта 1"}).encode()
    create_schema(validate_upload(uploaded(changed_mine)), user.pk)
    assert PowerCircuitSchema.objects.count() == 3
    user.delete()
    assert PowerCircuitSchema.objects.filter(uploaded_by__isnull=True).count() == 3
    assert PowerCircuitSchema.objects.get(name="Sample").payload == PAYLOAD


def test_metadata_label_depth_boundaries() -> None:
    payload = {"mine": "x" * 200, "locations": {"l" * 500: ["d" * 500]}}
    assert validate_upload(uploaded(json.dumps(payload).encode())).mine == "x" * 200
    schema = validate_upload(uploaded(name="n" * 200 + ".json"))
    assert schema.name == "n" * 200
    nested: object = "x"
    for _ in range(110):
        nested = [nested]
    with pytest.raises(InvalidSchemaError):
        validate_upload(uploaded(json.dumps({**PAYLOAD, "nested": nested}).encode()))
