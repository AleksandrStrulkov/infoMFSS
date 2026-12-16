from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from users.models import User
import logging

from django.views import View
from django.views.generic.edit import FormMixin

logger = logging.getLogger(__name__)


if TYPE_CHECKING:

    class LoggingBase(FormMixin, View):
        pass
else:
    LoggingBase = object


class LoggingMixin(LoggingBase):
    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            logger.info(
                f"Запрос: {request.method} {request.path} Пользователь: {cast("User", request.user).last_name} "
                f"{cast("User", request.user).first_name[0]}.{cast("User", request.user).middle_name[0]}.",
                extra={"classname": self.__class__.__name__},
            )
            return super().dispatch(request, *args, **kwargs)
        else:
            logger.info(
                f"Запрос: {request.method} {request.path} ANONYMOUS USER", extra={"classname": self.__class__.__name__}
            )
            return super().dispatch(request, *args, **kwargs)

    def form_invalid(self, form):
        user = cast("User", self.request.user)
        user_info = f"{user.last_name} ({user.email})" if user.is_authenticated else "Анонимный пользователь"
        error_message = (
            f"Ошибка валидации формы: {form.errors}. Пользователь: {user_info}). " f"Класс: {self.__class__.__name__}"
        )

        # Логирование ошибки
        logger.warning(error_message, extra={"classname": self.__class__.__name__})

        return super().form_invalid(form)


def logger_context_info(self):
    user = cast("User", self.request.user)
    if user.is_authenticated:
        return logger.info(
            f"Контекст обработан и выведен в шаблон. Пользователь: {user.last_name} {user.first_name[0]}"
            f".{user.middle_name[0]}.",
            extra={"classname": self.__class__.__name__},
        )
    return logger.info(
        "Контекст обработан и выведен в шаблон. Анонимный пользователь", extra={"classname": self.__class__.__name__}
    )


def logger_context_warning(self, e):
    user = cast("User", self.request.user)
    if user.is_authenticated:
        return logger.error(
            f"Ошибка обработки контекста {str(e)}. Пользователь: {user.last_name} {user.first_name[0]}"
            f".{user.middle_name[0]}.",
            extra={"classname": self.__class__.__name__},
        )
    return logger.error(
        f"Ошибка обработки контекста {str(e)}. Анонимный пользователь", extra={"classname": self.__class__.__name__}
    )


def logger_form_valid(self):
    user = cast("User", self.request.user)
    if user.is_authenticated:
        return logger.info(
            f"Форма успешно обработана. Пользователь: {user.last_name} {user.first_name[0]}.{user.middle_name[0]}.",
            extra={"classname": self.__class__.__name__},
        )
    return logger.error("Ошибка обработки формы. Анонимный пользователь", extra={"classname": self.__class__.__name__})
