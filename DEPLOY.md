# Инструкция по деплою

## SPEC-08: схемы электроснабжения в БД

Приоритет для локальной разработки: все Django-команды, миграции, pytest и gate выполнять в Docker с override, а не по устаревшим примерам запуска Python на хосте ниже:

```bash
docker compose -f docker-compose.yml -f docker-compose.local.yml exec -T web poetry run gate
```

Перед релизом сделать штатную резервную копию PostgreSQL и проверить восстановление. Новая модель `PowerCircuitSchema` хранит проверенный документ в `JSONField`; новая миграция обязательна. Порядок релиза:

1. В подготовленной Node-среде из `frontend/`: `npm ci`, `npm run build`, `npm run smoke` и целевые frontend/security проверки. Node не требуется для обслуживания production.
2. Собрать/обновить backend-образ с готовыми `static/power-circuit/` и закрытыми legacy JSON.
3. В согласованной БД применить миграции: `docker compose exec -T web python manage.py migrate`; проверить `showmigrations` и `makemigrations --check --dry-run`.
4. Выполнить `docker compose exec -T web python manage.py collectstatic --noinput`, перезапустить web при необходимости и проверить страницу под обычным пользователем и активным superuser.

Для локального окружения во всех командах пункта 3–4 использовать `docker compose -f docker-compose.yml -f docker-compose.local.yml exec -T web ...`. Override использует существующий том БД, не отдельную тестовую копию; не применять миграции к production-данным ради локальной проверки и не выполнять `down -v`.

- Все читатели `/power-circuit/` и API должны войти в систему. Загрузка доступна **только активному `is_superuser`**, не `is_staff` и не пользователю с правами на оборудование.
- POST `/power-circuit/schemas/upload/`: session auth, штатный CSRF; `.json` до 2 MiB и установленные SPEC-08 лимиты графа. Имя берётся из файла, шахта — из JSON. Сохранение только созданием; конфликт имени внутри шахты в БД → 409, существующая схема не заменяется.
- Общий каталог объединяет legacy-файлы и `db/<pk>`; GET `/power-circuit/schemas/db/<pk>/` читает из БД. Файловые идентификаторы и защищённое чтение сохраняются. Отсутствие legacy-каталога не скрывает DB-схемы.
- Загрузки **не** записываются в media/static/исходный каталог и не импортируются в `EquipmentInstallation`/`CableMagazine`. Payload не редактируется через admin. В admin `PowerCircuitSchema` активный superuser со штатным `is_staff` видит метаданные, дату/uploader и readonly-карточку без JSON, а кнопка «Загрузить JSON» ведёт на именованный `admin:infoMFSS_powercircuitschema_upload`. File-only форма использует те же лимиты и create-only сервис; штатный CSRF обязателен. Staff/model permissions недостаточны. Add/change/delete и bulk delete запрещены, duplicate/invalid показываются как ошибки HTML-формы (200), успешная загрузка перенаправляет в карточку (302); контракт API 201/409 не изменён. Расширение admin не требует новой миграции сверх 0084.
- `POWERCIRCUITSCHEMASDIR` по-прежнему задаёт закрытый legacy-каталог, доступный только web. Не монтировать его в Nginx и не включать JSON в публичные JS/CSS/maps/static.
- DB-схемы входят в штатный backup/restore БД. Отдельный writable volume не нужен. После релиза новые загрузки не требуют build/collectstatic.
- При ошибке последующего просмотра после успешного POST схема уже сохранена: повторять чтение, а не POST. Статический smoke не подтверждает работу в браузере.

## Настройка базы данных для разных окружений

### Локальная разработка (Windows)

1. **Использование SQLite (рекомендуется для разработки):**
   ```env
   USE_SQLITE=true
   ```
   - Не требует запуска PostgreSQL
   - Быстро и удобно для разработки
   - Миграции создаются и применяются без проблем

2. **Использование PostgreSQL локально:**
   ```env
   USE_SQLITE=false
   POSTGRES_HOST=localhost
   POSTGRES_PORT=5433
   POSTGRES_DB=infomfss
   POSTGRES_USER=postgres
   POSTGRES_PASSWORD=ваш_пароль
   ```
   - Требует запущенный PostgreSQL на порту 5433
   - Если возникают проблемы с кодировкой, используйте SQLite

### Docker (локальная разработка с Docker)

В `docker-compose.yml` уже настроено:
- `POSTGRES_HOST=db` (имя сервиса)
- `POSTGRES_PORT=5432` (внутренний порт контейнера)

**Важно:** 
- ❌ Не устанавливайте `USE_SQLITE=true` при работе в Docker!
- ✅ Все команды Django нужно запускать **внутри контейнера** через `docker-compose exec`

Файл `.env` должен содержать:
```env
POSTGRES_DB=infomfss
POSTGRES_USER=postgres
POSTGRES_PASSWORD=ваш_пароль
# POSTGRES_HOST=db устанавливается автоматически через docker-compose.yml
# POSTGRES_PORT=5432 устанавливается автоматически
```

**Правильные команды для работы в Docker:**

```bash
# Создание миграций (если запускаете локально на Windows с проблемами кодировки)
# Локально: poetry run python manage.py makemigrations (с USE_SQLITE=true)

# Применение миграций (ВСЕГДА внутри контейнера!)
docker-compose exec web python manage.py migrate

# Проверка подключения к БД
docker-compose exec web python manage.py check --database default

# Создание суперпользователя
docker-compose exec web python manage.py createsuperuser

# Сбор статики
docker-compose exec web python manage.py collectstatic --noinput
```

**Почему команды нужно запускать внутри контейнера:**
- В Docker окружении (Linux) нет проблем с кодировкой psycopg2
- PostgreSQL доступен по имени сервиса `db`
- Все переменные окружения правильно настроены

### Production (сервер)

1. **Создайте `.env` файл на сервере:**
   ```env
   SECRET_KEY=ваш_секретный_ключ
   POSTGRES_DB=infomfss
   POSTGRES_USER=postgres
   POSTGRES_PASSWORD=надежный_пароль_только_ASCII
   POSTGRES_HOST=db  # Или IP адрес сервера БД
   POSTGRES_PORT=5432
   DEBUG=False
   ALLOWED_HOSTS=ваш_домен.ru,IP_адрес
   ```

2. **Важно для production:**
   - ❌ **НЕ устанавливайте** `USE_SQLITE=true` в production
   - ✅ Используйте только PostgreSQL
   - ✅ Пароль должен содержать только ASCII символы (латинские буквы, цифры, стандартные символы)
   - ✅ Убедитесь, что файл `.env` сохранен в кодировке UTF-8

3. **Запуск в Docker:**
   ```bash
   docker-compose up -d
   ```

4. **Применение миграций:**
   ```bash
   docker-compose exec web python manage.py migrate
   ```

5. **Сбор статики:**
   ```bash
   docker-compose exec web python manage.py collectstatic --noinput
   ```

## Автоматическое определение окружения

Система автоматически определяет окружение:

- **Docker окружение:** определяется по наличию `POSTGRES_HOST=db` или файла `/.dockerenv`
  - Всегда использует PostgreSQL
  - Игнорирует `USE_SQLITE=true`

- **Локальное окружение:** определяется автоматически
  - Может использовать SQLite (если `USE_SQLITE=true`)
  - Или PostgreSQL (если параметры заданы и `USE_SQLITE=false`)

## Проверка подключения к БД

Перед деплоем проверьте подключение:

```bash
# В Docker
docker-compose exec web python manage.py check --database default

# Локально
poetry run python manage.py check --database default
```

## Миграции при деплое

### Важно: Разделение локальной разработки и Docker

**Проблема:** На Windows при локальном запуске через `poetry` может возникать ошибка кодировки с psycopg2. Это проблема Windows, а не вашего кода.

**Решение:** Разделить процесс:

1. **Создание миграций (локально на Windows):**
   ```bash
   # Установите USE_SQLITE=true в .env
   poetry run python manage.py makemigrations
   ```
   - Используйте SQLite для создания миграций локально
   - Это избегает проблем с кодировкой на Windows

2. **Применение миграций (ВСЕГДА в Docker!):**
   ```bash
   docker-compose exec web python manage.py migrate
   ```
   - В Docker все работает нормально, проблем с кодировкой нет
   - PostgreSQL доступен и работает корректно

3. **Проверка миграций:**
   ```bash
   docker-compose exec web python manage.py showmigrations
   docker-compose exec web python manage.py migrate --plan
   ```

## Резервное копирование БД

Перед деплоем создайте резервную копию:

```bash
# PostgreSQL
docker-compose exec db pg_dump -U postgres infomfss > backup.sql

# Восстановление
docker-compose exec -T db psql -U postgres infomfss < backup.sql
```

## Чеклист перед деплоем

- [ ] Файл `.env` создан и содержит все необходимые переменные
- [ ] `USE_SQLITE` не установлен в `true` (или отсутствует)
- [ ] `POSTGRES_PASSWORD` содержит только ASCII символы
- [ ] `DEBUG=False` в production
- [ ] `ALLOWED_HOSTS` содержит правильные домены/IP
- [ ] `SECRET_KEY` установлен и безопасен
- [ ] Миграции применены
- [ ] Статика собрана (`collectstatic`)
- [ ] Резервная копия БД создана
