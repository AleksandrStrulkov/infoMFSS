# Handoff: SPEC-06 — Общий quality gate

## 1. Метаданные
- Дата: 2026-12-16.
- Ветка: fix/vps-deploy-and-activation.
- База: 78d125d568261c79ab9f0caf571a3530afa477c9.
- Спецификация: .agents/specs/SPEC-06-quality-gate.md.
- Статус: НА НЕЗАВИСИМОМ РЕВЬЮ. Полный настроенный gate прошёл в работающем контейнере; strict и fresh-build ограничения ниже. READY не заявляется.

## 2. Что сделано
- Исправлена упаковка Poetry: явный пакет scripts и установленный entry point gate.
- Dev Dockerfile использует runtime requirements без замены файла pins, locked lint dependencies и only-root launcher. Для контейнера отключён выбор bind-mounted Windows .venv.
- Добавлены django-stubs/django-stubs-ext 5.1.3, зафиксирован basedpyright 1.23.1 (версия, применявшаяся локальным dev образом).
- Исправлены реальные ошибки текущего basic typing: TypedDict для nullable kwargs, описания динамических полей/миксинов для TYPE_CHECKING, точные casts declared field types без Any, HTTP response annotations.
- Gate вызывает basedpyright с конфигурационным include, а не передаёт '.', который переопределял include и проверял host .venv. Целевой режим сохранён, подпись проверки не обещает strict.
- Выполнен общий Ruff lint/format. Изменения вне импорта SPEC05 теперь явно входят в согласованную SPEC06.
- Runtime guards форм не позволяют clean падать на отсутствующих обязательных mine/block/subscriber; добавлены регрессионные тесты. Дополнительные runtime изменения: workbook без active sheet отклоняется явно, datetime определяется isinstance, optional importer проверяется перед вызовом, неверный импорт AlreadyRegistered исправлен, unnamed URL name нормализуется пустой строкой.
- Исправлены legacy factories и актуализированы __str__ ожидания. Добавлены содержательные проверки services/forms/legacy imports/utilities/report views.

## 3. Затронутые файлы
- Инструментарий: pyproject.toml, poetry.lock, Dockerfile.local, scripts/gate.py.
- Production typing/lint/guards: config/asgi.py, urls.py, wsgi.py; infoMFSS/admin.py, admin_import.py, admin_import_utils.py, admin_mixins.py, castom_widgets_form.py, forms.py, management/commands/initial_filling_bd.py, models.py, power_circuit_views.py, services.py, services_logger.py, views.py; manage.py; users/admin.py, forms.py, models.py, sms_utils.py, utilities.py, views.py.
- Tests: conftest.py, factories.py, test_models.py; новые deploy test_domain_forms.py, test_domain_services.py, test_import_utilities.py, test_legacy_excel_imports.py, test_report_views.py.
- Дополнительно в общем working diff присутствуют SPEC05/local compose файлы из предыдущего handoff.
- Предметных миграций, изменения production TLS/requirements/секретов нет. Commit/push не выполнялись.

## 4. Пакет доказательств
Префикс DC: `docker compose -f docker-compose.yml -f docker-compose.local.yml`.

### Финальный полный прогон после freeze кода и тестов
Команда: `DC exec -T web poetry run gate`.
Результат: **EXIT CODE 0**, выведено `[Quality Gate] ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ УСПЕШНО (Exit code: 0)!`.
- Ruff check: All checks passed.
- Ruff format --check: 63 files already formatted.
- basedpyright configured checks: 0 errors, 0 warnings, 0 notes. Фактический режим — прежний **basic**, не strict.
- pytest: **211 passed in 51.44s**.
- Coverage infoMFSS: **77.16%**, threshold70 достигнут, 3682 statements /841 missed.
- beacon_import_service coverage96%, forms91%, models87%, admin_import79%, services98%, utilities96%, views78%.
- Локальный лог сессии: C:/Users/astru/AppData/Local/Temp/claude/6ff9ee426f8df08e/04617321-967e-475d-9c0f-113e914eb467/tasks/bawmz2ga0.output. Лог временный; существенные результаты перенесены сюда.

Дополнительно исполнитель проверил `DC exec -T web python manage.py makemigrations --check --dry-run`: **No changes detected**; `python manage.py check`: 0 issues. Проверки запускались в Docker; рабочая БД не очищалась. Порог покрытия не снижался; skip/xfail/исключений ради прохождения не добавлялось.

## 5. Ограничения и оставшиеся решения
1. **Регламент strict не выполнен.** pyproject исходно basic и остаётся basic без ослабления. Отдельная strict оценка тех же 46 production файлов дала 1865 ошибок: UnknownMember556, UnknownArgument391, UnknownVariable328, MissingParameter208, UnknownParameter195, MissingTypeArgument160. Успех настроенного gate не является успехом strict. Требуется отдельное решение о масштабном strict-refactor или явном переходном регламенте; никакое исключение пользователем пока не согласовано.
2. **Свежая dev-сборка/пересоздание после правок не проверены.** Попытка `DC build web; DC up -d --no-deps web` заблокирована системой разрешений до выполнения из-за пересоздания общего web. Повтор не выполнялся и не передавался другому исполнителю в обход запрета. Для этого шага нужно явное разрешение пользователя. Gate выполнен в работающем web с установленными инструментами.
3. Локальное окружение использует существующий том БД; независимая копия не создавалась. Производственные данные не должны использоваться для тестов.
4. Независимый read-only reviewer запущен; отчёт ожидается в .agents/reviews/review-SPEC-06.md. Вердикта READY/APPROVED на момент записи нет.

## 6. Legacy-дефекты вне исправлений (для отдельного решения)
- import_cablemagazine_from_excel принимает distance='12.5' как float, а IntegerField после чтения даёт12. Десятичная запятая отвергается. Нужна явная валидация целого либо согласованная миграция DecimalField; новые тесты используют целочисленный контракт, корректность усечения не утверждают.
- POST отчётов сериализует incl_blocks через str(model), включая подпись шахты; GET-сервис ожидает title/sentinel. Возможен сломанный POST→GET roundtrip. Тест текущего POST фиксирует текущую сериализацию, не подтверждает корректность roundtrip. Production-исправление этого дефекта не выполнялось.
- Seed/wait_for_db, часть admin_mixins и редкие exception ветки остаются непокрытыми; seed не запускался ради процентов.

## 8. Повторная проверка свежего dev-образа и результат ревью
- Пользователь явно разрешил сборку и пересоздание только web. Сборка первоначально упала: общий .dockerignore исключал README.md, необходимый Poetry. Добавлен Dockerfile.local.dockerignore с минимальным разрешённым контекстом; production ignore не изменён.
- Повторная сборка успешно завершилась, пересоздан только web; БД и её том не пересоздавались. Таким образом ограничение fresh-build из раздела 5 п.2 закрыто.
- Первый gate в новом образе обнаружил недетерминированность UserFactory: случайное company/job могло превысить max_length=50. Поля location_of_work/post заменены фиксированными допустимыми тестовыми значениями.
- Финальный `docker compose -f docker-compose.yml -f docker-compose.local.yml exec -T web poetry run gate`: **Exit code: 0**, Ruff pass, format63, configured basic typing0/0/0, **211 passed in54.31s**, coverage **77.16%**. Лог: tasks/bdvid7avk.output текущей сессии.
- Независимое ревью: .agents/reviews/review-SPEC-06.md, **CHANGES_REQUESTED**. Главный Must Fix — не выполнен обязательный strict. Наличие успешного basic gate не снимает этот блокер. Остальные рекомендации/legacy-дефекты перечислены в review; новых дефектов SPEC05 atomicity/resolution не выявлено.
- Требуется решение пользователя: полноценный strict-refactor или явно согласованный переходный basic-регламент. Понижение/исключение самостоятельно не применяется. READY не заявляется.

## 7. Передача на ревью
Проверяется весь working diff от указанной базы, включая untracked файлы обеих спецификаций. Ревьюер должен оценить runtime guards, typing-only эквивалентность, отсутствие миграций, gate include semantics, осмысленность тестов и strict/fresh-build расхождения; не полагаться только на зелёный настроенный gate.
