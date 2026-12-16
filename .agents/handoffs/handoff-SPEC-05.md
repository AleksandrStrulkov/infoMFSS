# Handoff: SPEC-05 — Импорт биконов и локальное Docker-окружение

## 1. Метаданные
- Дата: 2026-12-16.
- Ветка: `fix/vps-deploy-and-activation`.
- Базовый commit SHA: `78d125d568261c79ab9f0caf571a3530afa477c9`.
- Спецификация: `.agents/specs/SPEC-05-beacon-import-tunnels.md`, одобрена пользователем.
- Дополнительное поручение: локальный Docker Compose без изменения production-конфигурации.
- Статус: РЕАЛИЗОВАНО, НО ПРИЁМКА ЗАБЛОКИРОВАНА. Полный gate != 0; READY не заявляется.

## 2. Что сделано
- Импорт Beacon точно разрешает шахту, блок и выработку без поиска по подстроке; отсутствие и неоднозначность диагностируются.
- Непустая новая выработка создаётся автоматически обычным ORM save с генерацией name_slag и модельными default-признаками. Длины title/name_slag проверяются до записи.
- Каждая строка сохраняет Tunnel и Beacon в transaction.atomic; ошибка откатывает строку, следующие строки импортируются независимо.
- NumberMine блокируется select_for_update до поиска Tunnel, сериализуя параллельные импорты биконов одной шахты.
- При отсутствии колонки выработка существующего Beacon сохраняется с проверкой шахты; пустая ячейка явно очищает связь.
- Инструкция формы обновлена. Добавлены 42 регрессионных/интеграционных случая, включая реальную конкуренцию PostgreSQL и откат после IntegrityError.
- Остальные Excel-импортёры не менялись: сравнение содержимого после `def import_tunnels_from_excel` с HEAD подтвердило совпадение.
- Добавлено локальное окружение HTTP: http://localhost:8081, runserver с автоперезагрузкой и инструментами проверки. Production Compose и TLS nginx не изменены.

## 3. Затронутые файлы
- Добавлено: `docker-compose.local.yml`, `Dockerfile.local`, `nginx/nginx.local.conf`.
- Добавлено: `infoMFSS/beacon_import_service.py`, `tests/tests_deploy/test_beacon_excel_import.py`.
- Изменено: `infoMFSS/admin_import.py` (Beacon и общий блок импортов), `infoMFSS/templates/admin/infoMFSS/beacon/import_excel.html`.
- Документация: `.agents/AGENTS.md`, утверждённая SPEC-05, этот handoff.
- Миграции: нет. Модели и их хуки не менялись. Commit/push не выполнялись.

## 4. Пакет доказательств (Quality Gate)

Для команд ниже префикс `DC` означает `docker compose -f docker-compose.yml -f docker-compose.local.yml`.

### Успешные проверки
- `DC config --quiet`: PASSED, Compose v5.1.3.
- Сборка `DC build web`: PASSED после добавления build-essential/libpcre3-dev/libssl-dev, необходимых uWSGI. Первая попытка без gcc завершилась ошибкой сборки wheel.
- `DC up -d --no-build`: PASSED; db healthy, web и nginx работают.
- `DC exec -T web python manage.py check`: PASSED, 0 issues.
- `DC exec -T web python -m pip check`: No broken requirements found.
- `curl.exe -s -o NUL -w '%{http_code}' http://localhost:8081/`: 302 (без TLS-ошибки/502).
- `DC exec -T web python -m py_compile infoMFSS/admin_import.py infoMFSS/beacon_import_service.py tests/tests_deploy/test_beacon_excel_import.py`: exit 0.
- `DC exec -T web python -m ruff check infoMFSS/beacon_import_service.py tests/tests_deploy/test_beacon_excel_import.py`: All checks passed.
- `DC exec -T web python -m ruff format --check` для этих новых файлов: 2 files already formatted.
- `git diff --check`: exit 0.
- До реализации два регрессионных теста падали: потеря новой выработки и неверное substring-сопоставление.
- Финальный целевой прогон `DC exec -T web python -m pytest tests/tests_deploy/test_beacon_excel_import.py -q --no-cov`: **42 passed in 23.73s**. Проверяется PostgreSQL, независимые соединения и фактическое ожидание FOR UPDATE через pg_stat_activity.
- Финальный deploy-прогон `DC exec -T web python -m pytest tests/tests_deploy --cov=infoMFSS --cov-report=term --cov-fail-under=70 -q`: **76 passed in 46.55s**, но exit 1 из-за coverage. Новый сервис: **95%**, приложение целиком: **38.31%** (порог 70%). Это не успешный quality gate.

### Блокеры
1. `DC exec -T web poetry run gate`: exit 1 до запуска проверок — Poetry предупреждает о неустановленном entry point и сообщает `/app/infomfss does not contain any element`. Причина — существующая упаковка проекта/отсутствующий пакет с автоматически определяемым именем. Настройки pyproject в рамках SPEC не менялись.
2. Тот же фактический скрипт запущен напрямую: `DC exec -T web python -m scripts.gate`. Exit 1 на первом шаге Ruff: **93 errors**, в том числе legacy E501/W291 в остальных импортёрах и нарушения других файлов. Следующие шаги полного gate не выполнялись. Не добавлялись ignore/noqa и не менялись нетронутые импортёры ради зелёного гейта.
3. Дополнительный basedpyright для service/tests: **80 errors**, главным образом отсутствие объявленных objects/_meta у Django-моделей и неточное выведение типов Django client без typing-интеграции. Это остаётся блокером, не считается успешной статической проверкой. Настройки/модели/typing-зависимости не менялись.
4. Отдельный полный тестовый прогон `DC exec -T web poetry run pytest tests --create-db --no-cov -q`: **83 passed, 3 failed, 1 error**. Ошибки в старых `tests/test_forms.py`, `tests/test_models.py`: фабрика передаёт Equipment несуществующие поля number_mine/subsystems/incl_blocks/equipment; старые ожидания __str__ InclinedBlocks/Cable расходятся с моделями. Их исправление требует отдельного согласования.
5. Общий порог покрытия 70% не достигнут. Снижать порог или исключать legacy-код из замера ради прохождения не предпринималось.

### Недействительные промежуточные прогоны
Координатор ошибочно запустил несколько pytest одновременно на общей тестовой БД, что вызвало flush deadlocks и дубли auth_permission. Эти результаты не использованы как доказательство дефекта кода. После завершения всех процессов выполнены последовательный прогон с --create-db (только тестовая БД), затем чистый targeted и финальный deploy-прогон. Рабочая БД не пересоздавалась.

## 5. Известные ограничения / Вопросы
- Нужны согласованные отдельные исправления упаковки Poetry/gate, типизации Django, legacy линтинга/тестов и покрытия. До этого задача не проходит обязательную общую приёмку.
- Local override использует существующий том PostgreSQL данного Compose-проекта. Не использовать production-данные для разработки; для независимой БД нужны отдельные project/credentials/порты. Том не удалялся; `down -v` не выполнялся.
- Порт 8080 занят другим процессом Windows; поэтому локальный HTTP — **8081**. Чужие процессы не останавливались.
- В local override POETRY_VIRTUALENVS_IN_PROJECT=false предотвращает использование хостового Windows .venv. При первой попытке Poetry сообщил о пересоздании /app/.venv; совместимость хостового окружения после этого не проверялась. Прямые Docker Python-команды успешно работают.
- Dev web не выполняет миграции, seed-команды и collectstatic автоматически. Существующие настройки/данные не изменяются его entrypoint.
- Блокировка шахты защищает именно импорты Beacon, не ручной CRUD или другие writers без аналогичной блокировки.
- Для восстановления ранее потерянных связей повторно загрузить исходный файл после установки исправления.
- Проверка браузером/ручная загрузка настоящего пользовательского файла не выполнялась; multipart путь проверен Django client.
- Ревьюер и Техлид ещё не выполняли приёмку, вердикта READY нет.

## 6. Локальный запуск
```sh
docker compose -f docker-compose.yml -f docker-compose.local.yml up -d --build
docker compose -f docker-compose.yml -f docker-compose.local.yml exec -T web python manage.py check
docker compose -f docker-compose.yml -f docker-compose.local.yml exec -T web python -m pytest tests/tests_deploy/test_beacon_excel_import.py -q --no-cov
docker compose -f docker-compose.yml -f docker-compose.local.yml exec -T web python -m scripts.gate
```

Последняя команда сейчас ожидаемо завершается ошибкой по перечисленным блокерам, не заменяет требование успешного полного gate. Доступ: http://localhost:8081. Не применять local override на сервере.
