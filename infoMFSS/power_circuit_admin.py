from __future__ import annotations

import logging
from typing import cast

from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.db.models import QuerySet
from django.http import HttpRequest, HttpResponse, HttpResponseNotAllowed, HttpResponseRedirect
from django.template.response import TemplateResponse
from django.urls import URLPattern, path, reverse
from django.utils.html import format_html
from django.utils.safestring import SafeString

from infoMFSS.models import PowerCircuitSchema
from infoMFSS.power_circuit_upload import (
    FileTooLargeError,
    InvalidSchemaError,
    SchemaExistsError,
    can_upload_schema,
    create_schema,
    validate_upload,
)
from users.models import User

logger = logging.getLogger(__name__)


class SchemaUploadForm(forms.Form):
    file = forms.FileField(
        label="JSON-файл", widget=forms.ClearableFileInput(attrs={"accept": ".json,application/json"})
    )


class PowerCircuitSchemaAdmin(admin.ModelAdmin):
    """Create through the shared upload boundary; existing records are view-only."""

    list_display = ("id", "name", "mine", "created_at", "uploaded_by")
    ordering = ("-created_at", "-pk")
    search_fields = ("name", "mine")
    fields = ("id", "name", "mine", "created_at", "uploaded_by", "viewer_link")
    readonly_fields = fields
    actions = None
    change_list_template = "admin/infoMFSS/powercircuitschema/change_list.html"

    def has_module_permission(self, request: HttpRequest) -> bool:
        return can_upload_schema(cast("User", request.user))

    def has_view_permission(self, request: HttpRequest, obj: PowerCircuitSchema | None = None) -> bool:
        return can_upload_schema(cast("User", request.user))

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: PowerCircuitSchema | None = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: PowerCircuitSchema | None = None) -> bool:
        return False

    def get_queryset(self, request: HttpRequest) -> QuerySet[PowerCircuitSchema]:
        return super().get_queryset(request).defer("payload").select_related("uploaded_by")

    @admin.display(description="Просмотр схем")
    def viewer_link(self, obj: PowerCircuitSchema) -> SafeString:
        return format_html('<a href="{}">Открыть схемы электроснабжения</a>', reverse("mfss:power_circuit"))

    def get_urls(self) -> list[URLPattern]:
        return [
            path("upload/", self.admin_site.admin_view(self.upload_view), name="infoMFSS_powercircuitschema_upload")
        ] + super().get_urls()

    def upload_view(self, request: HttpRequest) -> HttpResponse:
        if not can_upload_schema(cast("User", request.user)):
            raise PermissionDenied
        if request.method not in {"GET", "POST"}:
            return HttpResponseNotAllowed(["GET", "POST"])
        form = SchemaUploadForm(request.POST or None, request.FILES or None)
        status = 200
        if request.method == "POST" and form.is_valid():
            uploads = [upload for key in request.FILES for upload in request.FILES.getlist(key)]
            if len(uploads) != 1 or "file" not in request.FILES:
                form.add_error(None, "Отправьте ровно один JSON-файл.")
            else:
                try:
                    entry = create_schema(validate_upload(uploads[0]), request.user.pk)
                except FileTooLargeError:
                    form.add_error("file", "Размер файла превышает 2 MiB.")
                except InvalidSchemaError as error:
                    form.add_error("file", str(error))
                except SchemaExistsError:
                    form.add_error(None, "Схема с такими шахтой и именем уже существует. Переименуйте файл.")
                except Exception:
                    logger.exception("power_circuit_admin_storage_failed", extra={"user_id": request.user.pk})
                    form.add_error(None, "Не удалось сохранить схему. Повторите попытку позднее.")
                    status = 500
                else:
                    messages.success(request, "Схема сохранена.")
                    return HttpResponseRedirect(
                        reverse("admin:infoMFSS_powercircuitschema_change", args=[entry.id.split("/")[1]])
                    )
        context = {
            **self.admin_site.each_context(request),
            "title": "Загрузить JSON-схему",
            "opts": self.model._meta,
            "form": form,
        }
        return TemplateResponse(request, "admin/infoMFSS/powercircuitschema/upload.html", context, status=status)
