# Handoff: SPEC-08 — Загрузка JSON-схем электроснабжения в БД

## 1. Метаданные
- Дата: 2026-12-17 (UTC+3).
- Ветка: fix/vps-deploy-and-activation.
- Базовый commit SHA: 7d48b86b8fae18b6df91ca80b87df332b4ed38e3.
- Спецификация: specs/SPEC-08-power-circuit-json-upload.md; статус одобрен пользователем.
- Аудитория: ревьюер и техлид. Это сдача кодера, не вердикт READY.

## 2. Что сделано
- Независимая PowerCircuitSchema с JSONField, created_at, nullable SET_NULL uploaded_by и DB unique constraint (mine, name), без импорта в EquipmentInstallation/CableMagazine и без admin-редактирования payload.
- Отдельные POST upload и GET DB-схемы; общий детерминированный каталог legacy + db/<pk>, выборка только метаданных. Legacy resolver/идентификаторы и ограничения путей сохранены.
- Только активный is_superuser загружает; всем вошедшим доступно чтение, гости перенаправляются на login. Session auth/штатный CSRF, masked token в шаблоне, private/no-store для контролируемых API-ответов.
- Типизированный upload service/DTO: bounded read 2 MiB+1, UTF-8/BOM, запрет duplicate keys/NaN/Infinity/невалидного Unicode/чрезмерной вложенности, валидация locations/connections* и графовых лимитов. Атомарный create-only; именно unique conflict → 409, остальные ошибки хранения → безопасный 500 с traceback в журнале.
- React: группировка по mine, различение одноимённых источников, upload busy/reselection/errors, выбор сохранённого документа через GET, retry чтения без повторного POST, защита от поздних ответов и экспорта старой SVG.
- Strict Mermaid, экранирование подписей, восстановление текста через DOM text nodes до postprocess, DOMPurify на конечной SVG. Экспорт использует ту же безопасную SVG; JSON соответствует выбранному payload.
- Обновлены .agents/AGENTS.md и DEPLOY.md: хранение, доступ, backup, миграция/build/collectstatic.
- SPEC-07 изменения не редактировались, не сбрасывались; commit/push не выполнялись.

## 3. Затронутые файлы
- Добавлено: infoMFSS/power_circuit_upload.py; infoMFSS/migrations/0084_powercircuitschema.py; tests/tests_deploy/test_power_circuit_upload.py.
- Изменено: infoMFSS/models.py; infoMFSS/power_circuit_views.py; infoMFSS/urls.py; infoMFSS/templates/infoMFSS/power_circuit.html.
- Frontend: frontend/src/App.jsx; frontend/src/utils/jsonToMermaid.js; новые schemaApi.js, sanitizeSvg.js, restoreSvgLabels.js; package.json/package-lock.json; scripts/postprocess_check.mjs; новые scripts/upload_check.mjs и scripts/browser_upload_check.mjs; собранный static/power-circuit/app.js.
- Документация: .agents/AGENTS.md; DEPLOY.md; этот handoff.
- Миграция: 0084_powercircuitschema (CreateModel, обратимая, зависимости 0083 и AUTH_USER_MODEL).

## 4. Пакет доказательств (Quality Gate)
Все backend-команды выполнены только внутри Docker. Префикс D ниже:
`docker compose -f docker-compose.yml -f docker-compose.local.yml exec -T web`

| Команда | Результат |
|---|---|
| D poetry run gate | exit 0 два последовательных финальных прогона; Ruff PASSED; format PASSED; basedpyright 0 errors/warnings; **337 passed**, coverage **79.48%**; последний прогон 59.91s |
| D poetry run pytest tests/tests_deploy/test_power_circuit.py tests/tests_deploy/test_power_circuit_upload.py --no-cov --migrations --create-db -q | exit 0, **89 passed in 11.23s**, чистая мигрируемая TEST DB, включая настоящий двухпоточный конфликт |
| D python manage.py makemigrations --check --dry-run | exit 0, No changes detected |
| D python manage.py check | exit 0, no issues |
| D python -m py_compile infoMFSS/models.py infoMFSS/power_circuit_upload.py infoMFSS/power_circuit_views.py infoMFSS/urls.py infoMFSS/migrations/0084_powercircuitschema.py tests/tests_deploy/test_power_circuit_upload.py | exit 0 |
| D python manage.py collectstatic --noinput | exit 0, финальная сборка скопирована; предупреждения о дублирующихся admin/static путях, не ошибки |
| D python manage.py check --deploy | exit 0, но 6 предупреждений локального HTTP override: W004/W008/W009/W012/W016/W018; production readiness не подтверждена |
| git diff --check -- .agents/AGENTS.md DEPLOY.md frontend infoMFSS tests | exit 0 (исходники) |

Постоянные backend-тесты проверяют CSRF с enforce_csrf_checks, HttpOnly/session token, guest/ordinary/staff/permissions/inactive policy, persistence/другую сессию, limits/parser/семантику, 409 без overwrite, чужую IntegrityError → 500, реальный concurrent unique conflict, регистрозависимость, SET_NULL, metadata-only catalogue и single-query DB read. Файловая регрессия включена.

Промежуточный full gate однажды завершился exit 1 на teardown существующего beacon-теста: duplicate auth_permission при post_migrate. Ошибка не скрыта и тест не отключён. После освобождения тестовой БД два полных прогона и чистый migration-прогон завершились exit 0; production код ради этого не менялся. Первоначальные ошибки типов/ожидания trim исправлены до финальных прогонов.

Frontend-команды выполнены в host Git Bash из frontend/, Node v24.21.0/npm 11.19.0 (не в backend-образе):

| Команда | Результат |
|---|---|
| npm ci | exit 0; lock воспроизводим; 4 существующих security advisories |
| npm run build | exit 0; предупреждение о chunk >500 kB |
| npm run smoke | exit 0; 59 публичных JS/CSS без закрытых схем; это статическая проверка |
| npm run test:upload | exit 0; JSDOM API/helpers, ошибки/redirect/non-JSON, границы, strict SVG/XSS/resources |
| npm run test:browser | exit 0; установленный headless Edge через Playwright, production bundle, mocked Django API |
| npm run test:postprocess | exit 0; 5 legacy-схем в TD/LR, PROBLEMS none |
| npm audit --json | **exit 1**; 4 существующих advisories: 2 low, 1 moderate, 1 critical; не исправлялись обновлением всего стека |

В браузере реально проверены upload 400/403/409/413/500, повторный выбор файла, busy state, успешное сохранение с отказом каталога/GET и повтором чтения без POST, группировка, пустой каталог, XSS без исполнения в TD/LR, Zoom+/Reset и скачивание SVG/PNG/PDF/JSON; SVG совпадает с безопасной показанной SVG, JSON равен payload. Быстрые переключения/поздние ответы и capability=false не покрыты отдельным браузерным сценарием; защита request ID/AbortController сохранена. Это не screenshot visual inspection.

Новые зависимости: dompurify ^3.5.0 (lock 3.5.0), dev @playwright/test ^1.57.0 (lock 1.57.0). Небезопасная промежуточная версия sanitizer не оставлена. Временные baseline-скрипты удалены; tracked diagnostic pp_output_check.svg восстановлен. Найденный промежуточный overlap из-за чрезмерного экранирования исправлен точечно в escapeLabel; геометрия postProcessDiagram не менялась, финальная регрессия зелёная.

## 6. Одобренное расширение: Django admin (2026-12-17)

- Пользователь явно одобрил расширение SPEC-08; контракт §4 заменён на admin upload + readonly metadata, без изменения/удаления payload. Существующий запрет редактирования сохраняется, но уже не исключает admin загрузку.
- Регистрация в существующем MyAdminSite, отдельный `infoMFSS/power_circuit_admin.py`, file-only форма и шаблоны `infoMFSS/templates/admin/infoMFSS/powercircuitschema/{change_list,upload}.html`. Именованный URL `admin:infoMFSS_powercircuitschema_upload` (`/admin/infoMFSS/powercircuitschema/upload/`).
- Единый предикат активного superuser перенесён из views в upload service; admin и API используют его без дублирования. Штатный AdminSite дополнительно требует is_staff: superuser без staff сохраняет доступ к прежнему API, но не к admin. Staff даже со всеми model permissions запрещён.
- Только список метаданных/даты/uploader и readonly карточка со ссылкой на страницу просмотра, без JSON payload. QuerySet defer(payload)+select_related(uploaded_by), подтверждён постоянным тестом с тремя разными заполненными FK и одним запросом. Стандартные add/change/delete endpoints и bulk actions закрыты даже superuser.
- Загрузка использует существующие validate_upload/create_schema, производные name/mine, bounded read, 2 MiB и графовые лимиты. Не перезаписывает запись. Штатный CSRF, включая HttpOnly/session настройки. Ошибки duplicate/invalid/size — HTML form 200; успех — redirect 302; safe storage failure — 500. Исходный API 201/409/413 неизменён.
- Добавлено 21 постоянных тестов `tests/tests_deploy/test_power_circuit_admin.py`: guest/ordinary/staff/permissions/inactive/nonstaff-super, CSRF, save/duplicate/invalid/size/graph/multiple files, readonly/edit/delete bypass, metadata query и shared bounded validator.
- Обновлены SPEC-08, .agents/AGENTS.md, DEPLOY.md и этот handoff. Модель/миграция не изменены; новые миграции не нужны. SPEC-07 и frontend не редактировались; commit/push и dev/production migrate не выполнялись.

Проверки расширения (тот же D префикс):

| Команда | Фактический результат |
|---|---|
| D poetry run pytest tests/tests_deploy/test_power_circuit_admin.py --no-cov -q | exit 0, 21 passed in 3.56s (затем усилен populated-FK тест; включён в следующие успешные прогоны) |
| D python -m py_compile infoMFSS/admin.py infoMFSS/power_circuit_admin.py infoMFSS/power_circuit_upload.py infoMFSS/power_circuit_views.py tests/tests_deploy/test_power_circuit_admin.py | exit 0 |
| D python manage.py makemigrations --check --dry-run | exit 0, No changes detected |
| D poetry run pytest tests/tests_deploy/test_power_circuit.py tests/tests_deploy/test_power_circuit_upload.py tests/tests_deploy/test_power_circuit_admin.py --no-cov --migrations --create-db -q | exit 0, 110 passed in 12.99s; чистая TEST DB, без миграции dev DB |
| D poetry run gate | финальный exit 0: Ruff/format passed, basedpyright 0 errors/warnings, 358 passed in 65.52s, coverage 79.86%; admin module 100% |

Промежуточный gate остановился на 5 basedpyright ошибках: bool Protocol не соответствует Django field descriptor при статическом анализе User. Исправлено реальным типом User/AnonymousUser и явным bool на границе policy, без ignore/noqa; полный повторный gate зелёный.

Родительский агент отдельно сообщил успешные host `npm --prefix frontend run test:upload`, `test:browser`, `smoke` (59 файлов), `build`, `test:postprocess` и Docker collectstatic. Они не запускались повторно этим кодером; frontend не менялся. Admin проверен Django client/templates/forms, не live browser. Ранее зафиксированные ограничения (неприменённая 0084 в dev DB, npm audit, отсутствие live browser→Django E2E и финального reviewer/techlead verdict) сохраняются.

## 5. Известные ограничения / Вопросы
- Существующая dev DB **не мигрировалась**: showmigrations подтверждает [ ] 0084. Миграция реально применялась к чистой тестовой БД. Перед использованием страницы в существующем окружении согласовать БД, сделать backup и выполнить migrate; до этого DB-каталог не работает.
- Реальные браузерные проверки используют production bundle и mocked Django API: они не являются сквозной проверкой browser → живой Django → PostgreSQL. Серверные auth/CSRF/persistence проверены отдельно Django client в PostgreSQL тестах.
- Стандартный отказ CSRF остаётся ответом middleware Django (возможен HTML); не заменялся и не обходился.
- Полный git diff --check может находить trailing whitespace внутри сгенерированного Mermaid bundle (строковые литералы зависимости). Bundle вручную не редактировался; исходники проходят проверку.
- `npm audit` остаётся красным: Vite 5.4.21 critical GHSA-p4f5-76q4-ffq7 и другие dev-server advisories, esbuild 0.21.5 moderate GHSA-67mh-4wv8-2f99, Mermaid/KaTeX low GHSA-238p-pmpm-9mq7. Требуется отдельная задача обновления зависимостей с регрессией; security readiness не заявляется.
- Ревью и отдельная приёмка техлида не выполнялись; чужие review/verdict файлы SPEC-07 не изменялись.

## 7. Исправления независимого ревью M1 / S1 / S2 (2026-12-18)

Сдача для ревьюера и техлида; независимый review не изменён, APPROVED/READY не выставлены.
История выше сохранена; приведённые здесь результаты заменяют прежние пробелы S1/S2.

### Причина и исправление M1

До правок выполнена Node/JSDOM-проба исходного генератора и strict Mermaid: пример
110×500 дал `codeLength=58413`, один `g.node` с `Maximum text size in diagram exceeded`.
Promise успешно разрешался; это не ошибка JSON и не исключение Mermaid. Compact JSON
в этой пробе 55365 байт (пробелы Python-сериализации дают размер из review).

Добавлен общий `frontend/src/utils/renderDiagram.js`, который используется App и
постоянной full-pipeline регрессией. Конечный maxTextSize = **3 631 848 UTF-16 units**:

- 500 определений × (500 символов × 5 + 6 для №/<br/> + 64 служебных символа);
- 100 локаций × 500 повторных упоминаний × 16 символов ID/отступа/newline;
- 100 локаций × (500 × 5 + 128 служебных символов рамки/стиля);
- 500 развёрнутых связей × (500 × 5 + 64 служебных символа);
- 2048 для заголовка/classDef.

Экранируемые ASCII имеют максимум `#123;` (5); неэкранируемый astral символ
занимает 2 UTF-16 units. Определение узла теперь выдаётся один раз, повторные
локации упоминают только ID; счётчик локален каждому графу (node_0…node_499).
Верхняя оценка консервативна, проверяется компиляцией 500 узлов/100 локаций/
500 связей с 500-символьными сильно экранируемыми подписями. Этот compile fixture
проверяет математическую границу; это не benchmark полного 50k-membership layout.
Перед Mermaid есть проверка code.length; maxEdges=500 остаётся конечным.
Серверные лимиты, strict и DOMPurify не ослаблены.

До принятия SVG и после конечной санитизации проверяются реальные g.node и
точное множество сгенерированных topology ID; warning/error SVG не становится
рабочей схемой и не попадает в lastSvgRef для SVG/PNG/PDF экспорта. Подпись,
совпадающая с текстом warning, сама по себе не запрещается. Цепочка сохранена:
escape → strict Mermaid → восстановление text nodes → postprocess → DOMPurify.

### S1/S2 и постоянные регрессии

- `test:upload`: production renderDiagram, 110 реальных узлов с точными
  500-символьными подписями в TD/LR, реальный SVG export helper и совпадение
  экспортируемого SVG; отказ от успешно разрешившейся Mermaid warning SVG;
  сильное расширение экранирования, повторные memberships, детерминированный ID.
- `test:browser`: настоящий headless Edge, production bundle, mocked API.
  Различимые A/B, контролируемый поздний GET (тест снимает AbortSignal, чтобы
  response достиг requestId guards), задержка реального Mermaid Promise result,
  MutationObserver на кратковременный возврат A, точные имена/данные JSON/SVG B.
  Capability=false: нет input/button и POST. Старые сценарии retry только GET
  после сохранения сохранены, включая отказ каталога и последующего чтения.
- Browser M1: все 110 реальных устройств/точных подписей, TD/LR и SVG/JSON export.
- Browser S2: mine/name/location/device/cable с кавычками, entity-подобными
  строками, HTML/scripts, directives, javascript/data URL; точное отображение
  и экспорт, отсутствие исполнения/активных атрибутов и внешних запросов.
- Усиленные тесты нашли дополнительную потерю текста: Mermaid делит numeric
  entities между tspans и теряет пробелы при wrap. restoreSvgLabels теперь
  сканирует полный текст каждого SVG text, декодирует ровно один слой и пишет
  только nodeValue с сохранением tspan geometry. Пробелы экранируются лишь в
  подписях с метасимволами; обычная legacy-геометрия не меняется.

### Реальные проверки этой итерации

Backend D = `docker compose -f docker-compose.yml -f docker-compose.local.yml exec -T web`.
Все pytest последовательны, dev/production DB не мигрировались.

| Команда | Результат |
|---|---|
| D poetry run gate | exit 0; Ruff/format passed; basedpyright 0 errors/warnings; 358 passed in 71.08s, coverage 79.86%, Exit code: 0 |
| D poetry run pytest tests/tests_deploy/test_power_circuit.py tests/tests_deploy/test_power_circuit_upload.py tests/tests_deploy/test_power_circuit_admin.py --no-cov --migrations --create-db -q | exit 0; 110 passed in 14.39s; миграции только test DB |
| npm run build (frontend/, host Git Bash) | финальный exit 0; штатная сборка app.js; предупреждение chunk >500 kB |
| npm run smoke | финальный exit 0; 59 JS/CSS, без закрытых схем |
| npm run test:upload | финальный exit 0; JSDOM, не браузер |
| npm run test:browser | финальный exit 0; реальный Edge, mocked API; S1/S2/M1 и прежние PNG/PDF проверки |
| npm run test:postprocess | финальный exit 0; 5 legacy схем TD/LR, PROBLEMS none |
| git diff --check -- src scripts (из frontend/) | exit 0 |

Промежуточные отказы не скрыты: test:upload exit 1 из-за порядка импорта DOM shims
(исправлен), затем из-за split entities (исправлено восстановление). Browser exit 1
на точном hostile text выявил пропажу пробелов (исправлено escaping); последующие
assert harness уточнены для штатного suffix `.json` и различения visual cable wrap
от node tspans, без ослабления exact-text проверок. test:postprocess exit 1 после
экранирования всех пробелов обнаружил overlap legacy-кластеров; изменение сужено к
подписям с метасимволами, финальный полный прогон зелёный.

### Ограничения

Backend/admin и SPEC-07 исходники этой итерацией не изменялись; их auth/CSRF/
readonly/create-only проверены существующими Docker-тестами. Независимый review
не переписан. Commit/push отсутствуют. npm ci не повторялся: node_modules готовы,
зависимости/lock этой итерацией не менялись; advisories из истории не исправлялись.
Нет live browser→Django→PostgreSQL E2E, browser-admin, screenshot review,
collectstatic/restart/backup-restore в этой итерации. Максимальный бюджет проверен
компиляцией; полный layout всех сочетаний граничных графов не заявляется.
