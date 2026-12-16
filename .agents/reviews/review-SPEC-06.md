# Code Review: SPEC-06 (совокупный diff SPEC-05/SPEC-06)

## 1. Метаданные
- Дата/время: 2026-12-16 20:43 (UTC+3).
- Проверяемый commit SHA: `78d125d568261c79ab9f0caf571a3530afa477c9` (HEAD); working diff и untracked SPEC-05/SPEC-06, включая Dockerfile.local.dockerignore.
- Handoff: `.agents/handoffs/handoff-SPEC-05.md`, `.agents/handoffs/handoff-SPEC-06.md`.
- Прочитаны обе спецификации, AGENTS.md, reviewer.md, review-template и стандарты Python/error-handling/testing/logging/refactor.
- Исходники и тесты не изменялись. Создан только этот отчёт. Commit/push, pytest/gate, миграции, rebuild/recreate не выполнялись.
- Прочитан фактический полный gate log: `C:/Users/astru/AppData/Local/Temp/claude/6ff9ee426f8df08e/04617321-967e-475d-9c0f-113e914eb467/tasks/bawmz2ga0.output`.

## 2. Результат проверки по стандартам
- **PEP 8 и стиль (Ruff): OK.** Лог подтверждает Ruff check и format 63 файлов. Read-only `git diff --check` также без ошибок.
- **Типизация (basedpyright strict): замечания, блокер приёмки.** Настроенный basic: 0 errors / 0 warnings / 0 notes. Strict не пройден; переданная отдельная оценка — 1865 errors. Basic существовал в HEAD: это не понижение typeCheckingMode данным diff. Тем не менее обязательный strict-регламент не выполнен, исключение не согласовано.
- **Архитектура и слои: OK для SPEC-05.** Разрешение справочников находится в отдельном сервисе без HTTP-зависимостей.
- **База данных и ORM: OK для проверенных границ SPEC-05.** atomic на строку, исключение снаружи, счётчик успеха после выхода; блокировка шахты до разрешения Tunnel; create вызывает save. Найденные Tunnel не мутируются. Проверка name_slag соответствует реальному save. Долговечного кэша нет.
- **Runtime typing: предметная схема не изменена.** NullableOptions сохраняет прежние blank/null=True; TYPE_CHECKING id не создают runtime-поля. Перестановки Meta/методов не меняют хуки EquipmentInstallation/CableMagazine. Casts не преобразуют значения. Сообщение исполнителя makemigrations/check учитывается как внешнее доказательство, самостоятельно Django не запускался.
- **Gate include semantics: корректны.** Без аргумента basedpyright использует объявленный include config/infoMFSS/users вместо позиционного '.', захватывавшего посторонние пути. Targeted-режим остаётся явным. Это намеренное ограничение области production-типизации, не strict и не проверка всех tests/scripts.
- **Безопасность:** новые публичные endpoints не добавлены, существующая admin_view защита сохранена. Недостаточность model-permissions старых import endpoints не является новой регрессией: расширение разрешений явно исключено SPEC-05.
- **Доказательства тестов:** лог подтверждает 211 passed / 51.44s / infoMFSS 77.16%, threshold 70%, общий exit 0 в работающем web. SPEC-05 тесты действительно проверяют FK, откат после создания Tunnel, autocommit и ожидание PostgreSQL FOR UPDATE независимым соединением, а не SQLite-имитацию. Новые тесты в целом содержательные; ограничения ниже.
- **Poetry/dev Docker:** packaging scripts и only-root launcher согласованы. Dockerfile.local устанавливает runtime requirements и locked lint, не заменяет production pins; dockerignore ограничивает build context. Production Compose не изменён. Полной воспроизводимости чистого образа после итоговых правок НЕ доказано: fresh rebuild/recreate запрещён разрешениями, повтор не предпринимался. Это недостаток evidence, а не установленная ошибка сборки.

## 3. Найденные дефекты

### Критические блокеры (Must Fix)
1. **Несогласованный разрыв strict-регламента и фактического gate.** `.agents/AGENTS.md:119`, `.agents/agents/python-standards.md` требуют strict; `pyproject.toml:76` оставляет basic, `scripts/gate.py:20-21` запускает именно configured checks. Отдельная strict оценка дала 1865 ошибок; успешный basic gate не удовлетворяет этому обязательному арбитру. До APPROVED требуется либо реально выполненный strict-пайплайн, либо явное решение оператора о переходном регламенте с точными областью и долгом. Нельзя записать strict success или молча сменить стандарт. Handoff-SPEC-06 честно описывает разрыв; его документирование само по себе не является согласованием исключения.

### Замечания и рекомендации (Should Fix)
1. **Новый тест закрепляет ошибочную сериализацию report-фильтра.** `tests/tests_deploy/test_report_views.py:94-95` (финальный assertion `query["incl_blocks"] == [str(block)]`) принимает подпись модели вместо title. `InclinedBlocks.__str__` добавляет шахту, тогда как GET-сервисы сравнивают title/sentinel. POST с «Все уклонные блоки» превращается в фильтр по несуществующему title и может дать пустой результат. Это старый runtime-дефект, не введён данным diff; handoff его признаёт. Но тест не доказывает сохранение фильтров, несмотря на название. Нужен содержательный POST→GET roundtrip с непустыми данными при отдельном исправлении/согласованном legacy-контракте; не представлять данный assertion как доказательство корректности.
2. **Runtime guard BranchesBox изменён без отдельной регрессии на новую ветку.** `infoMFSS/forms.py:626` ограничивает проверку boolean_block наличием tunnel.inclined_blocks. Новый тест покрывает существующий tunnel с блоком, но не случай выбранного inclined_blocks при tunnel без блока, на котором guard меняет поведение. Добавить проверку ожидаемого контракта, не ограничиваться отсутствием исключения (SPEC-06 §3).
3. **Нужна разрешённая чистая dev-сборка перед утверждением воспроизводимости.** Проверить Dockerfile.local/lock/entrypoint/check/pip check/gate на свежем образе только после разрешения оператора. До этого действителен лишь gate уже работающего контейнера.
4. **Handoff-SPEC-05 — исторический, не итоговый статус совокупного diff.** Его утверждения «другие импортёры не менялись», «модели не менялись», «gate != 0» относятся к этапу SPEC-05 и уже не описывают совместное дерево SPEC-06. Явно обозначить исторический срез/ссылку на superseding handoff при финальной передаче.

### Технический долг / подтверждённое legacy, не новые регрессии
- `infoMFSS/admin_mixins.py:85`, назначения import_function в `infoMFSS/admin.py:115,150,165,188,339,356,389,412`: обычные функции как class attributes привязывают self. Восемь legacy admin Excel paths вызывают importer с лишним аргументом и попадают в error message. Это уже есть в HEAD; новые direct importer tests этот HTTP-path не покрывают. Не считать новые тесты доказательством работоспособности всего admin import UI.
- `infoMFSS/forms.py:1096`: при surface + inclined_blocks вызывается add_error для отсутствующего поля inclined_block, что даёт ValueError вместо form error. Дефект уже присутствует в HEAD; новый manual-form тест проверяет только surface без блока. Ветка add_error('mine') также использует отсутствующее имя, но её достижимость обычным POST ограничена фильтрацией surface queryset, поэтому отдельной воспроизведённой HTTP-ошибкой она здесь не объявляется.
- Пропуски уникальных идентификаторов Beacon сохраняются как пустые строки, minor=0 трактуется как пустое: это прежняя семантика, не новая nullable-миграция. Не заявлять её исправление.
- Усечение дробного CableMagazine.distance, спорная семантика manual percent, недостаточность model permissions — отдельные legacy-задачи; не выдаются за регрессии SPEC-05/SPEC-06.
- Удалён только неиспользуемый импорт CaptchaField: само поле CAPTCHA уже закомментировано в HEAD. Обвинение данного diff в снятии CAPTCHA было бы ложным.
- config/settings.py не входит в working diff относительно указанного HEAD; прежние настройки cookie/TLS не приписываются этой задаче.

## 4. Вердикт Ревьюера
**CHANGES_REQUESTED** — настроенный basic gate реально зелёный, но strict-регламент не выполнен и исключение не согласовано. Конкретной новой ошибки атомарности/разрешения Tunnel в SPEC-05 при статическом анализе и проверке assertions не выявлено. Fresh-build остаётся явно непроверенным, не объявляется ни успешным, ни сломанным. После решения Must Fix нужна повторная итоговая приёмка; указанные legacy-дефекты отделены от введённых изменений.
