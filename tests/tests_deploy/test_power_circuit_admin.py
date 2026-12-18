from __future__ import annotations

import io
import json
from unittest.mock import patch

import pytest
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, connection
from django.test import Client, RequestFactory
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from infoMFSS.models import PowerCircuitSchema
from infoMFSS.power_circuit import MAX_SCHEMA_BYTES
from infoMFSS.power_circuit_upload import validate_upload

PAYLOAD = {"mine": " Шахта 1 ", "locations": {"Депо": ["Устройство"]}, "extra": "<script>alert(1)</script>"}


def upload(content: bytes | None = None, name: str = " sample .JSON") -> SimpleUploadedFile:
    return SimpleUploadedFile(name, content if content is not None else json.dumps(PAYLOAD).encode())


def url(action: str, pk: int | None = None) -> str:
    return reverse(f"admin:infoMFSS_powercircuitschema_{action}", args=[pk] if pk is not None else None)


@pytest.fixture
def schema_admin_client(db: object) -> Client:
    user = get_user_model().objects.create(email="schema-admin@example.test", is_staff=True, is_superuser=True)
    client = Client()
    client.force_login(user)
    return client


@pytest.mark.django_db
@pytest.mark.parametrize("kind", ["guest", "ordinary", "staff", "permissions", "inactive", "nonstaff_super"])
def test_admin_policy_denies_all_non_admin_superusers(kind: str) -> None:
    record = PowerCircuitSchema.objects.create(name="sample", mine="x", payload=PAYLOAD)
    client = Client()
    if kind != "guest":
        user = get_user_model().objects.create(
            email=f"admin-{kind}@example.test",
            is_staff=kind in {"staff", "permissions", "inactive"},
            is_superuser=kind in {"inactive", "nonstaff_super"},
            is_active=kind != "inactive",
        )
        if kind == "permissions":
            user.user_permissions.add(*Permission.objects.filter(content_type__model="powercircuitschema"))
        client.force_login(user)
    expected = 403 if kind in {"staff", "permissions"} else 302
    for target in [url("changelist"), url("change", record.pk), url("upload"), url("add"), url("delete", record.pk)]:
        assert client.get(target).status_code == expected
        assert client.post(target, {"file": upload(), "payload": "{}", "post": "yes"}).status_code == expected
    if kind in {"staff", "permissions"}:
        assert url("changelist").encode() not in client.get(reverse("admin:index")).content
    assert PowerCircuitSchema.objects.count() == 1
    assert PowerCircuitSchema.objects.get().payload == PAYLOAD


@pytest.mark.django_db
def test_admin_valid_upload_metadata_readonly_and_immutable(schema_admin_client: Client) -> None:
    listing = schema_admin_client.get(url("changelist"))
    assert listing.status_code == 200
    assert url("upload").encode() in listing.content
    assert url("add").encode() not in listing.content
    page = schema_admin_client.get(url("upload"))
    assert page.status_code == 200
    assert b"multipart/form-data" in page.content
    assert b'name="payload"' not in page.content
    response = schema_admin_client.post(url("upload"), {"file": upload(), "name": "forged", "mine": "forged"})
    record = PowerCircuitSchema.objects.get()
    assert response.status_code == 302
    assert response["Location"] == url("change", record.pk)
    assert record.name == "sample" and record.mine == "Шахта 1"
    assert record.payload == PAYLOAD
    assert record.uploaded_by_id is not None
    detail = schema_admin_client.get(url("change", record.pk))
    assert detail.status_code == 200
    assert b'name="payload"' not in detail.content
    assert b"<script>alert(1)</script>" not in detail.content
    assert b'name="_save"' not in detail.content
    assert reverse("mfss:power_circuit").encode() in detail.content
    for target in [url("add"), url("change", record.pk), url("delete", record.pk)]:
        assert schema_admin_client.post(target, {"name": "forged", "payload": "{}", "post": "yes"}).status_code == 403
    assert schema_admin_client.get(url("add")).status_code == 403
    assert schema_admin_client.get(url("delete", record.pk)).status_code == 403
    schema_admin_client.post(url("changelist"), {"action": "delete_selected", "_selected_action": [record.pk]})
    record.refresh_from_db()
    assert record.name == "sample" and record.mine == "Шахта 1" and record.payload == PAYLOAD
    assert (
        schema_admin_client.post(url("upload"), {"file": upload(json.dumps({"mine": "Шахта 1"}).encode())}).status_code
        == 200
    )
    assert PowerCircuitSchema.objects.count() == 1


@pytest.mark.django_db
def test_admin_duplicate_preserves_original_and_shows_error(schema_admin_client: Client) -> None:
    assert schema_admin_client.post(url("upload"), {"file": upload()}).status_code == 302
    replacement = {**PAYLOAD, "locations": {"changed": ["changed"]}}
    response = schema_admin_client.post(url("upload"), {"file": upload(json.dumps(replacement).encode())})
    assert response.status_code == 200
    assert "уже существует" in response.content.decode()
    assert PowerCircuitSchema.objects.get().payload == PAYLOAD


@pytest.mark.django_db
@pytest.mark.parametrize(
    "raw,name,message",
    [
        (b"{", "sample.json", "корректный JSON"),
        (b"[]", "sample.json", "объектом"),
        (b"{}", "sample.txt", "расширением"),
        (b" " * (MAX_SCHEMA_BYTES + 1), "sample.json", "2 MiB"),
        (json.dumps({"mine": "x", "locations": {"l": [str(i) for i in range(501)]}}).encode(), "s.json", "500"),
    ],
)
def test_admin_invalid_upload_has_friendly_errors(
    schema_admin_client: Client, raw: bytes, name: str, message: str
) -> None:
    response = schema_admin_client.post(url("upload"), {"file": upload(raw, name)})
    assert response.status_code == 200
    assert message in response.content.decode()
    assert not PowerCircuitSchema.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize("files", [{}, {"file": [upload(), upload()]}, {"file": upload(), "other": upload()}])
def test_admin_requires_exactly_one_file(schema_admin_client: Client, files: dict[str, object]) -> None:
    assert schema_admin_client.post(url("upload"), files).status_code == 200
    assert not PowerCircuitSchema.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize("session_csrf", [False, True])
def test_admin_standard_csrf(session_csrf: bool, settings: object) -> None:
    from django.test import override_settings

    user = get_user_model().objects.create(email="admin-csrf@example.test", is_staff=True, is_superuser=True)
    client = Client(enforce_csrf_checks=True)
    client.force_login(user)
    with override_settings(CSRF_USE_SESSIONS=session_csrf, CSRF_COOKIE_HTTPONLY=True):
        page = client.get(url("upload"))
        token = page.content.decode().split('name="csrfmiddlewaretoken" value="')[1].split('"')[0]
        assert client.post(url("upload"), {"file": upload()}).status_code == 403
        assert client.post(url("upload"), {"file": upload()}, HTTP_X_CSRFTOKEN="bad").status_code == 403
        assert not PowerCircuitSchema.objects.exists()
        assert client.post(url("upload"), {"file": upload()}, HTTP_X_CSRFTOKEN=token).status_code == 302


@pytest.mark.django_db
def test_admin_reuses_validation_and_bounded_read(schema_admin_client: Client) -> None:
    class BoundedStream(io.BytesIO):
        name = "sample.json"
        size = 0

        def read(self, size: int = -1) -> bytes:
            assert size == MAX_SCHEMA_BYTES + 1
            return super().read(size)

    stream = BoundedStream(json.dumps(PAYLOAD).encode())
    with patch("infoMFSS.power_circuit_admin.validate_upload", wraps=validate_upload) as validator:
        assert schema_admin_client.post(url("upload"), {"file": upload()}).status_code == 302
        validator.assert_called_once()
        assert validator(stream).payload == PAYLOAD


@pytest.mark.django_db
def test_admin_metadata_query_omits_payload_and_joins_uploader(schema_admin_client: Client) -> None:
    for index in range(3):
        uploader = get_user_model().objects.create(email=f"query-uploader-{index}@example.test")
        PowerCircuitSchema.objects.create(name=str(index), mine="x", payload=PAYLOAD, uploaded_by=uploader)
    model_admin = admin.site._registry[PowerCircuitSchema]
    request = RequestFactory().get(url("changelist"))
    with CaptureQueriesContext(connection) as queries:
        records = list(model_admin.get_queryset(request))
        assert {record.uploaded_by.email for record in records} == {
            f"query-uploader-{index}@example.test" for index in range(3)
        }
    assert len(queries) == 1
    assert '"payload"' not in queries[0]["sql"]
    assert "JOIN" in queries[0]["sql"]
    with CaptureQueriesContext(connection) as queries:
        assert schema_admin_client.get(url("changelist")).status_code == 200
    assert all('"payload"' not in query["sql"] for query in queries)


@pytest.mark.django_db
def test_admin_storage_error_is_safe_and_methods_bounded(schema_admin_client: Client) -> None:
    with patch("infoMFSS.power_circuit_admin.create_schema", side_effect=IntegrityError("private internal error")):
        response = schema_admin_client.post(url("upload"), {"file": upload()})
    assert response.status_code == 500
    assert "Не удалось сохранить" in response.content.decode()
    assert b"private internal error" not in response.content
    assert not PowerCircuitSchema.objects.exists()
    assert schema_admin_client.put(url("upload"), {}).status_code == 405
