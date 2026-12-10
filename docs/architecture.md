# Архитектура ÉLIXIR

Состояние на 10 декабря 2026 года. Серверный монолит на FastAPI, Jinja2, SQLAlchemy 2, SQLite, Alembic. Клиент использует локальные CSS, HTMX и vanilla JS. Бизнес-правила в сервисах; маршруты проверяют права и вход, управляют представлением и вызывают сервисы.

~~~mermaid
flowchart LR
    B["Браузер"] --> M["FastAPI: middleware, session, CSRF"]
    M --> P["public / auth / shop"]
    M --> A["Специализированные admin routers"]
    M --> R["Контролируемый /media"]
    P --> S["store, recommendations, site_settings, content"]
    A --> T["products, inventory, media, catalog_csv, content, backups, audit, permissions"]
    P --> J["Jinja2 / HTML"]
    A --> J
    S --> O["SQLAlchemy models"]
    T --> O
    O --> D[("SQLite")]
    T --> F["MEDIA_ROOT"]
    R --> D
    R --> F
    T --> K["BACKUP_ROOT (private)"]
    B --> L["/static: CSS, JS, legacy images"]
    X["Alembic / seed / migration CLI"] --> D
    X --> F
    Y["Offline restore CLI"] --> K
    Y --> D
    Y --> F
~~~

## Компоненты

| Путь | Назначение |
|---|---|
| app/main.py, app/dependencies.py | Маршрутизация, контекст пользователя, CSRF, глобальные настройки и шаблоны, безопасная отдача зарегистрированного медиа |
| app/core/database.py, settings.py, security.py | SessionLocal, FK, unicode_lower, .env, Argon2id, подписи |
| app/routers/public.py, auth.py, shop.py | Витрина, вход, корзина, checkout, профиль |
| app/routers/admin_dashboard.py | Обзор за период, поиск, навигация и уведомления по правам |
| admin_products.py, admin_taxonomy.py, admin_media.py | Редактор, SKU, ноты, фото, бренды/категории, медиатека и замена содержимого |
| admin_operations.py | Склад, заказы, клиенты, отзывы |
| admin_content.py, admin_csv.py, admin_settings.py | CMS, CSV, настройки, сотрудники, аудит и копии |
| admin.py | Legacy CRUD справочников и совместимые маршруты; регистрируется последним |
| app/services/ | store, recommendations, products, inventory, media, content, catalog_csv, permissions, audit, site_settings, backups |
| app/models.py | 27 предметных ORM-таблиц |
| app/templates/admin, app/static | Общий shell, страницы, локальные ресурсы; legacy-фото при наличии |
| scripts/ | seed, generate_assets, migrate_media, restore_backup |
| tests/ | Unit/HTTP/Playwright на временных БД |

## Обработка и транзакции

Middleware определяет пользователя и сессионный CSRF, получает настройки магазина и страницы CMS. Специализированные маршруты зарегистрированы перед динамическим legacy CRUD. Роутер получает Session через Depends(get_db). Для оформления, отмены и импорта SQLite резервирует запись до актуальной проверки (BEGIN IMMEDIATE); остатки, движение склада и заказ сохраняются согласованно. Суммы в тыйынах, снимки позиции сохраняются при покупке. Checkout дополнительно сверяет подписанный расчёт с текущей корзиной.

При загрузке media сервис декодирует файл, генерирует ключ и миниатюру; БД хранит метаданные, файлы находятся в MEDIA_ROOT. После отката новые файлы удаляются, после успешного удаления записи — удаляются её файлы. Замена содержимого сохраняет ID и ссылки, меняет ключи и удаляет старые файлы после commit. Отдача /media сверяет ключ с БД; статический каталог остаётся для UI и старых фото.

Настройки site_settings управляют витриной и доступными способами доставки/оплаты. CMS выбирает опубликованные коллекции, страницы и баннеры с учётом периода. Резервные копии — приватные ZIP с БД и зарегистрированными файлами. Восстановление только после остановки сервера, отдельным CLI.

Подробнее: [БД](database.md), [медиа](media-architecture.md), [права](permissions.md), [копии](backup-and-restore.md), [безопасность](security.md).
