# Handoff: SPEC-07 — сериализация фильтров списковых отчётов

## 1. Метаданные
- Дата/время: 2026-12-17, завершение после 18:05 (UTC+3).
- Ветка: `fix/vps-deploy-and-activation`.
- Базовый commit SHA: `7d48b86b8fae18b6df91ca80b87df332b4ed38e3`.
- Спецификация: `.agents/specs/SPEC-07-report-filter-serialization.md`.
- Основание реализации: прямое поручение пользователя реализовать утверждённую спецификацию. В самом файле SPEC осталась исходная отметка «ожидает одобрения»; файл не редактировался.
- Статус кодера: реализация и полный gate завершены; требуется независимое ревью и приёмка техлида. Коммиты и push не выполнялись.

## 2. Что сделано
- До правок production-кода добавлен `test_beacon_post_follow_finds_selected_block`: настоящий блок `12` с FK шахты, два ожидаемых бикона (установленный и неустановленный), исключаемый бикон блока `13`. На исходном коде POST → GET возвращал пустой `beacon_list`; тест упал на сравнении конкретных объектов, exit code 1. После исправления тот же тест проходит, проверяет HTML, Location, отсутствие error_message, total=2 и true_count=1.
- Причина: cleaned_data содержит InclinedBlocks; ручная сборка Location неявно использовала `__str__`, а сервис сравнивал `inclined_blocks__title`. Дополнительно отсутствовало URL-кодирование.
- Добавлен `build_filter_url(route, params)` с контрактом `Sequence[tuple[str, str | None]] -> str`: reverse + urlencode, исключается только None, пустая строка сохраняется, пустой набор возвращает маршрут без `?`.
- Семь form_valid передают явные `.title`: equipment, cable, box, beacon, project_equipment, project_cable, visual. У Visual необязательные equipment/cable действительно отсутствуют в URL при None.
- Обновлён старый тест, ожидавший str(block), добавлен follow-up GET.
- Добавлены HTTP/service/unit-регрессии: четыре отчёта с конкретным блоком; выполненные/невыполненные Execution; «Все уклонные блоки» с FK и без FK, с конкретной шахтой и «Все шахты»; прямой GET; пустая выборка и GET без параметров; несовместимые шахта/блок; настоящие названия со скобками, Unicode и `& + # =`; оба project-отчёта; три варианта Visual; helper.
- Сравнительные SQL-тесты выявили существующий N+1 на шести табличных отчётах. До адресной загрузки связей рост с 1 до 5 строк/добавлением четырёх блоков: beacon 20→36, box 23→51, equipment 26→54, cable 29→69, project_equipment 18→42, project_cable 20→52. Добавлены select_related для подписей блоков и непосредственно используемых шаблонами связей. После исправления все шесть тестов подтверждают одинаковое число запросов на малом и большом наборе; глобальный жёсткий бюджет не задан.
- SQL-семантика фильтров, базовый execution_bool=True, объединение Visual, публичные ключи и маршруты сохранены.

## 3. Затронутые файлы
- Добавлено: `infoMFSS/filter_urls.py`.
- Добавлено: `tests/tests_deploy/test_report_filter_urls.py` (48 тестовых случаев).
- Изменено: `infoMFSS/views.py` — семь типизированных form_valid, явные значения, общий helper; удалено дублирующее логирование внутри заменённого метода.
- Изменено: `infoMFSS/forms.py` — select_related(number_mine) у вариантов блока, подписи и валидация не изменены.
- Изменено: `infoMFSS/services.py` — related_fields и адресная select_related без изменения filter_config/base_filter.
- Изменено: `tests/tests_deploy/test_report_views.py`.
- Добавлено: `.agents/handoffs/handoff-SPEC-07.md`.
- Миграции: нет. `models.py`, `__str__`, save-хуки и schema БД не изменены. Прикладные данные не исправлялись; тестовые записи создавались pytest в тестовой БД.
- Исходный untracked SPEC сохранён.

## 4. Пакет доказательств (Quality Gate)

Все команды приложения выполнялись в работающем локальном Docker с override. Для сокращения ниже `DC` означает:

```text
docker compose -f docker-compose.yml -f docker-compose.local.yml
```

| Проверка | Команда | Результат / код |
|---|---|---|
| Контейнеры | `DC ps` | web-local работает; db healthy; nginx 127.0.0.1:8081; 0 |
| Логи | `DC logs --tail=100 web` | прочитаны до реализации; 0 |
| Исходный gate | `DC exec -T web poetry run gate` | 211 passed, coverage 77.16%, Exit code: 0 |
| RED до production-правок | `DC exec -T web poetry run pytest tests/tests_deploy/test_report_filter_urls.py --no-cov -q` | 1 failed: пустой beacon_list вместо двух ожидаемых объектов; 1 |
| Первое подтверждение исправления | `DC exec -T web poetry run pytest tests/tests_deploy/test_report_filter_urls.py tests/tests_deploy/test_report_views.py --no-cov -q` | 34 passed; 0 |
| Полный целевой набор | `DC exec -T web poetry run pytest tests/tests_deploy/test_report_views.py tests/tests_deploy/test_report_filter_urls.py tests/tests_deploy/test_domain_services.py tests/tests_deploy/test_domain_forms.py --no-cov -q --tb=line --show-capture=no` | 120 passed; 0 |
| Синтаксис всех шести Python-файлов | `DC exec -T web python -m py_compile infoMFSS/filter_urls.py infoMFSS/views.py infoMFSS/forms.py infoMFSS/services.py tests/tests_deploy/test_report_filter_urls.py tests/tests_deploy/test_report_views.py` | 0 |
| Финальный gate, повторный прогон | `DC exec -T web poetry run gate` | 259 passed за 59.41s; Exit code: 0 |
| Пробелы diff | `git diff --check` | 0; только стандартные предупреждения Git о LF/CRLF |

Финальный полный gate:
- Ruff: **PASSED**, All checks passed!
- Ruff format: **PASSED**, 65 files already formatted (фактический режим скрипта gate).
- basedpyright: **0 errors, 0 warnings, 0 notes**. Используется существующий configured basic-режим проекта; конфигурация не менялась, strict-режим не заявляется.
- pytest: **259 passed, 0 failed**.
- Coverage infoMFSS: **77.75%**, порог 70% выполнен; helper 100%.
- Вывод: `[Quality Gate] ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ УСПЕШНО (Exit code: 0)!`.
- Полный gate после реализации прошёл дважды (60.15s и 59.41s).

Промежуточная отладка: у новой кабельной тестовой фабрики сначала отсутствовали обязательные distance/unit; исправлены тестовые данные, не схема и не assertions. После этого оставались только шесть подтверждённых SQL-growth failures; они устранены адресной загрузкой связей. Начальный ruff check сообщил длину строк; ruff format исправил форматирование, финальный gate чистый. Подавления, skip/xfail и ослабление gate не добавлялись.

## 5. Известные ограничения / Вопросы
- Старые URL с `incl_blocks=12 (НШ-1)` не нормализуются: нужно повторно отправить форму.
- Неоднозначность одинаковых title у нескольких блоков в ModelChoiceField не устранена; переход на PK/скоупирование требует отдельной спецификации.
- Поиск использует прямую Beacon.inclined_blocks; косвенная связь tunnel.inclined_blocks не подставляется.
- Пользовательские/production-записи конкретного бикона не проверялись и не изменялись. Доказательства основаны на изолированных регрессионных данных.
- Существующий print(context) и прочая legacy-логика Visual вне заменённого form_valid оставлены вне scope.
## 6. Доработка по независимому ревью — R1 (2026-12-17, 18:54 UTC+3)

Статус кодера: исправление R1 реализовано и проверено; требуется повторное независимое ревью. Исходный отчёт `.agents/reviews/review-SPEC-07.md` и его CHANGES_REQUESTED не изменялись; APPROVED кодером не выставляется.

### Причина и адресное исправление
Первоначальные шесть SQL-тестов проверяли реальные строки, но для project_equipment не заполняли point_phone/branches_box. Поэтому утверждение раздела 2 об отсутствии роста относилось только к проверенным обычным установкам, а не ко всем ветвям шаблона. Ревью выявило эту слепую зону.

В `ProjectEquipmentFilterService.related_fields` заменён путь `point_phone` на `point_phone__tunnel`, добавлен `branches_box__tunnel`. Остальные фильтры и семантика выдачи не изменены; nullable-связи остаются необязательными.

В `tests/tests_deploy/test_report_filter_urls.py` добавлен постоянный параметризованный тест `test_project_equipment_linked_locations_have_constant_queries` с тремя вариантами: plain, point_phone, branches_box. Каждый вариант создаёт сначала одну, затем пять установок с отдельными непустыми выработками. Используются обычные `objects.create()` и `EquipmentInstallation.save()`; телефонный save-хук получает существующую подсистему АТС. Проверяются точные множества объектов контекста, названия всех выработок и установок/точек/коробок в HTML, для телефонов — абонентские номера, отсутствие error_message и равенство числа SQL-запросов. Обычная установка проверяет сохранение строк с пустыми nullable-связями.

### RED/GREEN и фактические запросы
До изменения сервиса новая регрессия запущена командой:

```text
DC exec -T web poetry run pytest tests/tests_deploy/test_report_filter_urls.py -k linked_locations --no-cov -q --tb=short --show-capture=no
```

Результат: **2 failed, 1 passed, 48 deselected; exit 1**. Падения точно воспроизводят R1:
- point_phone: **13 → 17** запросов;
- branches_box: **14 → 22** запроса;
- plain: проверка равенства прошла (точные числа в RED отдельно не выводились).

После исправления: **3 passed, 48 deselected; exit 0**. Дополнительный диагностический запуск через `DC exec -T web poetry run python -` вызвал тот же pytest с `-k linked_locations --no-cov -q -s --log-level=CRITICAL` и временно обернул только `CaptureQueriesContext.__exit__`, чтобы вывести фактические числа без изменения файлов/SQL/assertions. Результат по каждому варианту:

| Вариант | 1 строка | 5 строк |
|---|---:|---:|
| plain | 12 | 12 |
| point_phone | 12 | 12 |
| branches_box | 12 | 12 |

Тест не привязан к числу 12: постоянный assert требует строго одинаковое число запросов на малом/большом наборе, бюджет не ослаблялся. В файле теперь **51 тестовый случай**.

### Проверки после R1
- `DC exec -T web poetry run ruff format tests/tests_deploy/test_report_filter_urls.py infoMFSS/services.py` — exit 0.
- `DC exec -T web python -m py_compile tests/tests_deploy/test_report_filter_urls.py infoMFSS/services.py` — exit 0.
- `DC exec -T web poetry run pytest tests/tests_deploy/test_report_filter_urls.py tests/tests_deploy/test_report_views.py tests/tests_deploy/test_domain_services.py tests/tests_deploy/test_domain_forms.py --no-cov -q` — **123 passed за 8.57s, exit 0**.
- `DC exec -T web poetry run gate` — **262 passed за 59.16s**, покрытие **78.29%**, Ruff check PASSED, Ruff format 65 files already formatted, configured basedpyright **0 errors, 0 warnings, 0 notes**. Финальная строка: **ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ УСПЕШНО (Exit code: 0)**.
- `git diff --check` — exit 0 (стандартные LF/CRLF warnings).

Изменения этой доработки ограничены `infoMFSS/services.py`, `tests/tests_deploy/test_report_filter_urls.py` и этим handoff. Сериализация, schema, модели, save-хуки, подписи, namespace и публичные поля фильтров не менялись. Предыдущие изменения сохранены. Production-данные не использовались; down -v, коммиты и push не выполнялись.
