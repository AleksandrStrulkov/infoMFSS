from __future__ import annotations

import logging
from dataclasses import asdict
from typing import cast

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404, HttpRequest, JsonResponse
from django.http.response import HttpResponseBase
from django.urls import reverse
from django.views import View
from django.views.generic import TemplateView

from infoMFSS.power_circuit import SchemaUnavailableError, list_schemas, read_schema
from infoMFSS.power_circuit_upload import (
    FileTooLargeError,
    InvalidSchemaError,
    SchemaExistsError,
    SchemaNotFoundError,
    can_upload_schema,
    create_schema,
    list_database_schemas,
    read_database_schema,
    validate_upload,
)
from users.models import User

logger = logging.getLogger(__name__)


def _error_response(code: str, message: str, status: int) -> JsonResponse:
    return JsonResponse({"error": {"code": code, "message": message}}, status=status)


class PowerCircuitView(LoginRequiredMixin, TemplateView):
    template_name = "infoMFSS/power_circuit.html"

    def get_context_data(self, **kwargs: object) -> dict[str, object]:
        context = super().get_context_data(**kwargs)
        context["can_upload_schema"] = can_upload_schema(cast("User", self.request.user))
        return context


class PrivateSchemaView(LoginRequiredMixin, View):
    """Prevent caches from retaining JSON, controlled errors or login redirects."""

    http_method_names = ["get", "head", "options"]

    def dispatch(self, request: HttpRequest, *args: object, **kwargs: object) -> HttpResponseBase:
        try:
            response = super().dispatch(request, *args, **kwargs)
        except Http404:
            response = _error_response("not_found", "Схема не найдена.", 404)
        response["Cache-Control"] = "private, no-store"
        return response


class PowerCircuitCatalogView(PrivateSchemaView):
    def get(self, request: HttpRequest) -> JsonResponse:
        entries = list_schemas() + list_database_schemas()
        entries.sort(key=lambda entry: (entry.mine, entry.name, entry.id))
        return JsonResponse({"schemas": [asdict(entry) for entry in entries]})


class PowerCircuitSchemaView(PrivateSchemaView):
    def get(self, request: HttpRequest, mine_dir: str, filename: str) -> JsonResponse:
        try:
            schema = read_schema(mine_dir, filename)
        except SchemaUnavailableError as error:
            raise Http404("Схема не найдена") from error
        return JsonResponse(schema)


class PowerCircuitDatabaseSchemaView(PrivateSchemaView):
    def get(self, request: HttpRequest, pk: int) -> JsonResponse:
        try:
            schema = read_database_schema(pk)
        except SchemaNotFoundError as error:
            raise Http404("Схема не найдена") from error
        return JsonResponse(schema.payload)


class PowerCircuitUploadView(PrivateSchemaView):
    http_method_names = ["post"]

    def post(self, request: HttpRequest) -> JsonResponse:
        if not can_upload_schema(cast("User", request.user)):
            return _error_response("permission_denied", "Загрузка доступна только активному суперпользователю.", 403)
        if request.content_type != "multipart/form-data":
            return _error_response("invalid_schema", "Отправьте один JSON-файл в поле file.", 400)
        files = [upload for key in request.FILES for upload in request.FILES.getlist(key)]
        if len(files) != 1 or "file" not in request.FILES:
            return _error_response("invalid_schema", "Отправьте ровно один файл в поле file.", 400)
        try:
            schema = validate_upload(files[0])
            entry = create_schema(schema, request.user.pk)
        except FileTooLargeError:
            return _error_response("file_too_large", "Размер файла превышает 2 MiB.", 413)
        except InvalidSchemaError as error:
            return _error_response("invalid_schema", str(error), 400)
        except SchemaExistsError:
            return _error_response("schema_exists", "Схема с такими шахтой и именем уже существует.", 409)
        except Exception:
            logger.exception("power_circuit_schema_storage_failed", extra={"user_id": request.user.pk})
            return _error_response("storage_error", "Не удалось сохранить схему. Повторите попытку позднее.", 500)
        response = JsonResponse({"schema": asdict(entry)}, status=201)
        response["Location"] = reverse("mfss:power_circuit_db_schema", kwargs={"pk": int(entry.id.split("/")[1])})
        return response
