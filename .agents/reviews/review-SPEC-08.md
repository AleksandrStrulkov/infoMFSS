# Code Review: SPEC-08

## 1. Метаданные
- Дата: 2026-12-17 (UTC+3).
- Проверяемый базовый commit SHA: 7d48b86b8fae18b6df91ca80b87df332b4ed38e3; проверена незакоммиченная реализация в ветке fix/vps-deploy-and-activation, включая untracked-файлы.
- Handoff-документ: `.agents/handoffs/handoff-SPEC-08.md`.
- Контракт: `.agents/specs/SPEC-08-power-circuit-json-upload.md`, включая admin-расширение §4.
- Аудитория: кодер и техлид. Это независимое ревью, не приёмка READY.
- Предыдущего review-SPEC-08.md не было (проверено Glob перед созданием).
- SPEC-07 исключена из анализа; её исходники и отчёты не изменялись. Полный gate закономерно запускает и её тесты.

## 2. Результат проверки по стандартам
- PEP 8 и стиль (Ruff): OK; полный gate прошёл.
- Типизация (basedpyright): OK, 0 errors / 0 warnings.
- Архитектура и слои: OK; единые validate_upload/create_schema и policy, DTO на сервисной границе; HTTP-ошибки обрабатываются во views/admin.
- База данных и ORM: OK; JSONField, nullable SET_NULL uploader, именованный UniqueConstraint, короткая atomic create-only операция. Только ожидаемый unique conflict преобразуется в SchemaExistsError. Реальный двухпоточный конфликт прошёл на тестовой PostgreSQL. Каталог выбирает pk/mine/name; admin defer(payload)+select_related(uploaded_by), включая populated-FK тест.
- Безопасность и логирование: подтверждённого обхода auth/CSRF/admin readonly либо stored XSS в проверенных сценариях не найдено. Обнаружен функциональный дефект на допустимом размере текста графа (M1).

### Проверенные границы
- LoginRequiredMixin сохраняет закрытое чтение; DB URL объявлен раньше файлового и использует отдельный lookup. Upload проверяет active superuser, не staff/model permission; admin дополнительно использует штатный admin_view/is_staff.
- API и admin используют общий bounded read 2 MiB+1; валидатор проверяет UTF-8/BOM, duplicate keys, NaN/Infinity/нефинитные float, Unicode NUL/surrogates, глубину, locations и все case-insensitive connections*, развёрнутые связи и лимиты. Дополнительные содержательные поля не вырезаются из payload.
- Стандартные admin add/change/delete запрещены, actions=None; карточка readonly без payload. Ошибки admin оцениваются как HTML form 200/302/500, не по статусам JSON API. Штатный CSRF, включая HttpOnly/session варианты, подтверждён Django client.
- Прочитан legacy resolver адресно для отсутствующего каталога и совместимости: его path/symlink/size проверки не изменены. Постоянные legacy-тесты прошли.
- Цепочка рендера: escapeLabel → strict Mermaid → restoreSvgLabels только через text nodes → postprocess (проверены DOM/text операции) → DOMPurify конечной SVG с запретом активных тегов/href и внешних CSS URL. Экспорт получает ту же конечную SVG; JSON экспорт берёт выбранный payload.
- Группировка по отображаемому mine и различение одноимённых источников присутствуют. Busy/reselection, пустой каталог, ошибки и повтор GET после успешного POST с отказом чтения проверены существующим реальным браузерным скриптом с mocked API.

### Реально выполненные проверки
Backend-префикс D во всех строках ниже:
`docker compose -f docker-compose.yml -f docker-compose.local.yml exec -T web`

| Команда | Код / результат |
|---|---|
| `git status --short`; `git diff --stat`; scoped `git diff` | 0; сначала зафиксирован рабочий diff, untracked исходники прочитаны отдельно |
| `D poetry run gate` | 0; Ruff/format passed, basedpyright 0 errors/warnings; **358 passed in 61.82s**, coverage **79.86%**; присутствует `Exit code: 0` |
| `D poetry run pytest tests/tests_deploy/test_power_circuit.py tests/tests_deploy/test_power_circuit_upload.py tests/tests_deploy/test_power_circuit_admin.py --no-cov --migrations --create-db -q` | 0; **110 passed in 13.01s**, миграции только тестовой БД; запущено после завершения gate, без параллельного pytest |
| `npm --prefix frontend run build` | Успешно; Vite built in 11.13s; предупреждение chunk >500 kB |
| `npm --prefix frontend run smoke` | Успешно; 59 публичных JS/CSS, закрытых схем не найдено; static smoke |
| `npm --prefix frontend run test:upload` | Успешно; helpers/API/security, **JSDOM**, не браузер |
| `npm --prefix frontend run test:browser` | Успешно; реальный headless Edge, production bundle, **mocked API**, не live Django E2E |
| `npm --prefix frontend run test:postprocess` | Успешно; 5 legacy-схем, TD/LR, `PROBLEMS: none` |
| Вышеперечисленные npm-команды выполнены последовательно одним PowerShell-вызовом | Общий exit 0; отдельных `$LASTEXITCODE` для промежуточных команд wrapper не печатал; все пять скриптов дошли до своих сообщений об успехе |
| `git diff --check -- frontend/src frontend/scripts infoMFSS/power_circuit_admin.py infoMFSS/power_circuit_upload.py infoMFSS/power_circuit_views.py infoMFSS/models.py infoMFSS/migrations/0084_powercircuitschema.py tests/tests_deploy/test_power_circuit_upload.py tests/tests_deploy/test_power_circuit_admin.py` | 0; только предупреждение LF/CRLF |
| `D python -c ...` (чтение установленного Django admin/change_list.html) | 0; object-tools-items не скрывается условием has_add_permission |
| `D python manage.py shell -c ...` (validate_upload на BytesIO, без ORM-записи) | 0; `accepted_nodes=110 bytes=55478`, см. M1 |
| `node --input-type=module` через Bash heredoc, без записи файлов (jsonToMermaid → Mermaid → restore → postprocess → sanitize) | 0; `codeLength=58413`, конечный текст `Maximum text size in diagramexceeded`, один `g.node`, см. M1 |

Первая попытка inline Node-пробы через PowerShell завершилась exit 1 **до запуска Node**: quoting регулярного выражения разорвало строку, `Unexpected token ')'` / `'||' is not a valid statement separator`. Это ошибка запуска проверочной команды, не дефект продукта; та же гипотеза затем воспроизведена Bash heredoc без изменения исходников.

`npm ci` не запускался: зависимости подготовлены, build и все scripts запускаются. Lock просмотрен по diff; чистая установка lock независимо в этом ревью не повторялась. Новый npm audit не выполнялся; advisory из handoff не выдаются за независимо проверенный результат и не считаются новым дефектом SPEC-08.

## 3. Найденные дефекты

### Must Fix

#### M1 — Medium — Допустимая загрузка превращается в SVG предупреждения вместо схемы
- **Статус:** CONFIRMED, воспроизведено серверным валидатором и полной frontend render-цепочкой в JSDOM. Это не предположение и не live-browser E2E.
- **Место:** `frontend/src/App.jsx:24-46` (configureMermaid не согласует maxTextSize с upload-контрактом); `frontend/src/App.jsx:96-100` (результат Mermaid безусловно считается успешной схемой).
- **Воспроизведение:** JSON `{mine:'x', locations:{zone: Array.from({length:110}, (_,i) => String(i).padStart(3,'0') + 'x'.repeat(497))}}`; сериализовать и загрузить как valid.json. Это 110 уникальных устройств, одна локация, без связей, каждая подпись ровно 500 символов, всего 55 478 байт. `validate_upload` принимает его без ошибок.
- **Ожидается:** валидная по §3.4 схема после сохранения отрисовывает устройства в рамках согласованных ограничений, а SVG/PNG/PDF экспорт отражает эту топологию.
- **Фактически:** генератор создаёт 58 413 символов Mermaid; остаётся default `maxTextSize=50000`. `mermaid.render` не бросает исключение, а возвращает диаграмму с единственным узлом-предупреждением `Maximum text size in diagram exceeded`. Восстановление/postprocess/sanitize проходят успешно; App сохраняет эту SVG в lastSvgRef как нормальный результат, поэтому она доступна для экспорта под именем сохранённой схемы.
- **Нарушение:** SPEC-08 §3.4 (допускается до 500 узлов и подписи до 500 символов), §3.5 (отрисовка сохранённого JSON и корректный экспорт), acceptance §5 о рендере/TD-LR/экспорте.
- **Рекомендация кодеру:** согласовать безопасный ограниченный бюджет Mermaid с максимальным генерируемым текстом по одобренному контракту, учитывая расширение при escape; не отключать security/ресурсные ограничения без замены. Добавить постоянную интеграционную frontend-проверку валидной длинной схемы и экспортируемого результата, не только успешности Promise. Простое распознавание warning-SVG улучшит диагностику, но само по себе не обеспечит поддержку допустимого контрактом графа.

### Should Fix / пробелы доказательств
- **S1 — Low — поздние ответы и capability=false не покрыты постоянным браузерным сценарием.** `frontend/scripts/browser_upload_check.mjs:24-45` всегда отдаёт capability=true, использует один payload для всех GET и задерживает только POST. Поэтому не доказывает, что при быстрых переключениях/запоздавшем GET или render экспорт соответствует новому выбранному payload; также нет отдельного browser утверждения об отсутствии upload input/button у обычного пользователя. AbortController/requestId/cancelled-проверки в реализации есть, подтверждённой гонки не найдено. Добавить различимые payload A/B и управляемые задержки, проверить DOM и JSON/SVG экспорт, а также capability=false. Основание: SPEC-08 §3.5 и acceptance §5. Это пробел регрессии, не заявление об обнаруженном обходе прав.
- **S2 — Low — security-тесты слабо проверяют сохранность отображаемого текста.** `frontend/scripts/upload_check.mjs:35-43` проверяет отсутствие активных тегов и только наличие «ТШМ», но не точное безопасное отображение кавычек/entity-подобных строк/директив в location/device/cable. Нет полного browser payload с атакующими mine/name и проверки отсутствия внешних запросов. Подтверждённого XSS не найдено; рекомендуется расширить assert, не заменять parser sanitizer regex.

### Технический долг и ограничения / непроверенные критерии
- Live browser → Django → PostgreSQL E2E не запускался. Браузер с mocked API не доказывает серверные auth/CSRF/persistence; эти границы проверены отдельно Django client. Admin client/templates/forms не выдаются за браузерный admin-тест.
- Dev/production DB не мигрировались. 0084 проверена целевым pytest с миграциями на тестовой БД; её отсутствие в существующей dev DB — ограничение развёртывания, не предлагается обходить каталогом без БД.
- Collectstatic, restart/persistence через реальный перезапуск приложения, backup/restore и визуальный screenshot review в этой проверке не выполнялись. Persistence проверена ORM и другой HTTP-сессией.
- Граничные backend-тесты узлов/рёбер отдельно проходят, но не проверяют полный рендер допустимого длинного графа — поэтому 100% coverage upload/admin и зелёный gate не исключили M1.
- Известные npm advisories из handoff вынесены отдельно от новых дефектов; общий аудит стека не проводился.
- Исходники и постоянные тесты не исправлялись, commit/push не выполнялись. Обязательный build заново генерировал статику; минифицированный bundle целиком не читался и вручную не редактировался. После build scoped status по static показывает только ранее изменённый app.js, новых путей нет.

## 4. Вердикт Ревьюера

**CHANGES_REQUESTED**.

Полный gate и все запрошенные frontend-проверки зелёные; серверные upload/admin границы хорошо покрыты. Однако M1 подтверждает, что валидная по контракту сохраняемая схема не отображается, а SVG предупреждения ошибочно признаётся успешной и экспортируется. До устранения M1 и добавления регрессии APPROVED не выдаётся. Вердикт техлида READY не создавался.

---

# Повторное независимое ревью исправлений M1 / S1 / S2

## 1. Метаданные
- Дата: 2026-12-18.
- База: 7d48b86b8fae18b6df91ca80b87df332b4ed38e3, рабочее дерево ветки fix/vps-deploy-and-activation, включая untracked исходники.
- Контракт: SPEC-08 целиком, включая admin-расширение §4; handoff §7 проверен как описание, не как доказательство.
- Аудитория: кодер и техлид. Предыдущий CHANGES_REQUESTED выше сохранён как история; актуальный вердикт — в конце этого дополнения.
- Первые действия: git status --short, scoped diff/stat; новые renderDiagram/restoreSvgLabels/sanitizeSvg/schemaApi и scripts прочитаны отдельно. SPEC-07 не исправлялась и не сбрасывалась.

## 2. Результат проверки по стандартам
- Ruff / форматирование: OK, полный Docker gate.
- basedpyright: OK, 0 errors / 0 warnings.
- Архитектура: App и интеграционная регрессия используют один production renderDiagram. Политика загрузки и validate_upload/create_schema общие для API/admin.
- Backend/admin: адресно проверены policy, bounded read, графовые лимиты, create-only, readonly и metadata-only выборки; подтверждённых регрессий в рамках повторного ревью нет. Зелёное покрытие не использовалось вместо анализа содержания проверок.
- Безопасность: strict Mermaid и конечный DOMPurify сохранены; восстановление entities выполняется через nodeValue, не HTML. Экспорт SVG берёт конечную безопасную SVG.

### M1 — закрыто
- renderDiagram.js:13–17 задаёт конечный бюджет 3 631 848 UTF-16 units, :51 проверяет code.length до Mermaid, :24 сохраняет maxEdges=500. Сервер по-прежнему допускает 500 уникальных узлов, 500 развёрнутых связей, 100 локаций, подписи до 500 code points и файл до 2 MiB.
- Независимо проверена верхняя оценка: определения 1 285 000 + memberships 800 000 + локации/стили 262 800 + связи 1 282 000 + шапка 2048 = 3 631 848. Каждая экранируемая ASCII-точка даёт максимум 5 units; astral Unicode даёт 2, что меньше этой оценки. В муфте добавляются максимум № и <br/> (6 units). Отступы, разделители, формы и class names укладываются в 64/128/2048 служебные резервы.
- Допущения обеспечены кодом: safeIdCounter находится внутри makeIdRegistry; максимум node_499. emittedDefinitions глобален только в пределах одного вызова генератора; последующие memberships выдают один ID, dedup устройств выполняется внутри каждой локации. Информационные блоки используют отдельный root dedup. Даже повторный root ID после subgraph не нарушает консервативную оценку memberships.
- Пример 110×500 прошёл production pipeline в JSDOM и реальном Edge: 110 g.node, точные подписи в TD/LR, SVG равен показанной конечной SVG, JSON равен выбранному payload, имена скачиваний соответствуют выбранной записи.
- assertTopologySvg проверяет точное множество topology IDs до postprocess и после конечной санитизации, а не текст подписи. Независимая проба корректной подписи, совпадающей с warning text, не была отвергнута; astral Unicode и entity-подобный буквальный текст также прошли TD/LR. Проверка ID совместима с фактически установленным Mermaid; при будущей смене формата ID потребуется регрессия.
- Независимо получена настоящая warning SVG от Mermaid с maxTextSize=50000 и подставлена как успешно разрешившийся результат mermaid.render в production renderDiagram: pipeline отклонил её. В App присваивание lastSvgRef происходит только после успешного await renderDiagram; catch очищает рабочую SVG и ref. Warning не становится рабочим SVG/PNG/PDF экспортом; исходный JSON остаётся отдельным видом экспорта.
- Граничная независимая проба 500 узлов / 100 повторных memberships / 500 связей с максимальным escaping: code.length=3 409 558 < бюджета; mermaid.parse прошёл. Это генерация и parser check, НЕ полный layout/render максимального графа.

### S1 — закрыто в проверяемом объёме
- browser_upload_check.mjs:76–159 использует различимые A/B. Поздний GET действительно снимает AbortSignal у native fetch, ждёт server-side readGate и фиксирует декодирование ответа A после выбора/экспорта B. Исходный controller.signal при этом остаётся aborted: сценарий доказывает совокупную защиту, но не изолированно каждую из requestId и aborted-проверок.
- Render-сценарий перехватывает реальный Promise result с value.svg и markerA, не создаёт фиктивную SVG; waiting/release обязательны, поэтому неиспользованный перехват привёл бы к таймауту. Перед release выбран B. Проверки ждут реальный B и browser frames, а не только успешный Promise.
- После выбора B наблюдается MutationObserver по childList/subtree/characterData, отдельно проверяется немедленная очистка старой SVG; DOM и повторный SVG/JSON экспорт содержат B и не содержат A. Имена benign A/B проверяются точно.
- В capability=false сценариях кнопка и file input отсутствуют в DOM (count=0), не просто hidden/disabled. Mock HTTP запрещает POST; это не заменяет серверную авторизацию. Независимая server policy подтверждена прочитанными Django-тестами и полным gate.
- Существующий upload-сценарий последовательно моделирует 201 → отказ каталога → отказ GET → успешный retry. Счётчик POST не увеличивается; повторяется чтение.

### S2 — закрыто в проверяемом объёме
- browser_upload_check.mjs:178–209 проверяет атакующие mine/name/location/device/cable с кавычками, HTML/scripts, entity-подобными строками, Mermaid directives, javascript/data URL.
- Точные option labels и текст location/device/cable проверяются в TD/LR и скачанной SVG; JSON сопоставляется целиком с payload. Восстановление визуальных пробелов кабельных переносов отделено от node tspans.
- Проверены отсутствие активных тегов/event/href атрибутов, parser errors, window.pwned и dialogs. Все внешние запросы перехватываются, записываются и затем приводят к провалу assertClean, а не молча игнорируются.
- Ограничение: это репрезентативный hostile fixture, не исчерпывающая проверка всех Unicode/whitespace и всех возможных layout. Обычные Mermaid wrap и оформление муфт не объявляются побуквенно тождественными исходному JSON.

### Независимо выполненные команды
Backend D: docker compose -f docker-compose.yml -f docker-compose.local.yml exec -T web.

| Проверка | Фактический результат |
|---|---|
| D poetry run gate | exit 0; Ruff/format OK; basedpyright 0 errors/warnings; 358 passed in 70.44s; coverage 79.86%; Exit code: 0 |
| npm --prefix frontend run test:upload | exit 0, production pipeline/JSDOM, exact 110 labels TD/LR и экспорт |
| npm --prefix frontend run test:browser | exit 0, реальный Edge / mocked HTTP; повторён после свежей сборки |
| npm --prefix frontend run test:postprocess | exit 0, 5 legacy схем TD/LR, PROBLEMS: none |
| npm --prefix frontend run build | exit 0, Vite 11.00s; предупреждение chunk >500 kB |
| npm --prefix frontend run smoke | exit 0, 59 публичных JS/CSS без закрытых схем |
| Независимый inline Node/JSDOM probe | exit 0: warning через production pipeline отклонён, Unicode/entity labels и warning-подобная подпись приняты, boundary code 3 409 558 прошёл mermaid.parse |
| git diff --check -- frontend/src frontend/scripts | exit 0 |

## 3. Найденные дефекты

### Must Fix
Нет подтверждённых блокеров в исправлениях M1/S1/S2. Прежний M1 устранён.

### Should Fix
- **S3 — Low, точность доказательств:** upload_check.mjs:75–84 вызывает только jsonToMermaid и asserts по строке, не mermaid.parse. Поэтому постоянный граничный тест — проверка генерации/бюджета, а не компиляция Mermaid. Формулировки «compile fixture» в handoff следует уточнить; полезно закрепить mermaid.parse отдельным постоянным assert. В этом ревью parser check выполнен независимо и успешно; функциональный блокер не обнаружен.

### Технический долг / непроверенное
- Полный layout максимального графа с 50 000 memberships не выполнялся; верхняя оценка текста и parse не доказывают время/память или геометрию всех максимальных топологий. Это явно не выдается за нагрузочный benchmark.
- PNG/PDF проверены существующим браузерным сценарием на малой схеме; для 110×500 и максимального графа они отдельно не проверялись. Старый canvas sizing код не изменялся; общая приёмка экспорта произвольно больших raster размеров не заявляется.
- Нет live browser→Django→PostgreSQL E2E, browser-admin и screenshot review. Backend policy/CSRF/persistence проверяются отдельно Django client, не mocked HTTP.
- В этой итерации не повторялись npm ci/audit, целевой pytest --migrations, collectstatic, dev/production migrate, restart и backup/restore. Исторические результаты handoff не объявлены заново полученными.
- Production исходники и тесты не исправлялись; изменён только этот review. Статика пересобрана штатным Vite build; bundle вручную не редактировался и целиком не читался. SPEC-07 и остальные пользовательские исходники сохранены. Commit/push не выполнялись.

## 4. Вердикт Ревьюера

**APPROVED** — для повторного ревью исправлений SPEC-08 M1/S1/S2. Блокер M1 устранён, пробелы S1/S2 закрыты содержательными постоянными сценариями и независимыми прогонами; полный gate зелёный. S3 — неблокирующее уточнение тестового доказательства. Передать техлиду; это не отдельный вердикт READY и не подтверждение production deployment.

