# База данных ÉLIXIR

SQLAlchemy 2 и SQLite; 27 ORM-таблиц (служебная alembic_version отдельно). Денежные поля *_tyiyn — целые числа; FK включаются на каждом соединении. Индексы и ограничения определены в app/models.py и migrations/versions.

## ER-диаграмма

~~~mermaid
erDiagram
    USERS ||--o{ SESSIONS : authenticates
    USERS o|--o| CARTS : owns
    USERS ||--o{ FAVORITES : saves
    USERS o|--o{ ORDERS : places
    USERS ||--o{ REVIEWS : writes
    USERS o|--o{ ORDER_STATUS_HISTORY : changes
    USERS o|--o{ PROMO_CODE_USAGES : redeems
    USERS o|--o{ MEDIA_ASSETS : uploads
    USERS o|--o{ STOCK_MOVEMENTS : acts
    USERS o|--o{ AUDIT_LOGS : acts
    BRANDS ||--o{ PRODUCTS : makes
    CATEGORIES ||--o{ PRODUCTS : groups
    FRAGRANCE_FAMILIES o|--o{ PRODUCTS : classifies
    PRODUCTS ||--o{ PRODUCT_VARIANTS : has
    PRODUCTS ||--o{ PRODUCT_IMAGES : displays
    PRODUCTS ||--o{ PRODUCT_NOTES : describes
    FRAGRANCE_NOTES ||--o{ PRODUCT_NOTES : defines
    PRODUCTS ||--o{ FAVORITES : saved
    PRODUCTS ||--o{ REVIEWS : reviewed
    CARTS ||--o{ CART_ITEMS : contains
    PRODUCT_VARIANTS ||--o{ CART_ITEMS : selected
    PROMO_CODES o|--o{ CARTS : applies
    PROMO_CODES o|--o{ ORDERS : applies
    PROMO_CODES ||--o{ PROMO_CODE_USAGES : tracks
    ORDERS ||--o| PROMO_CODE_USAGES : records
    ORDERS ||--o{ ORDER_ITEMS : contains
    PRODUCT_VARIANTS o|--o{ ORDER_ITEMS : historical_ref
    ORDERS ||--o{ ORDER_STATUS_HISTORY : logs
    PRODUCT_VARIANTS ||--o{ STOCK_MOVEMENTS : records
    ORDERS o|--o{ STOCK_MOVEMENTS : causes
    MEDIA_ASSETS o|--o{ BRANDS : logo
    MEDIA_ASSETS o|--o{ BRANDS : cover
    MEDIA_ASSETS o|--o{ CATEGORIES : image
    MEDIA_ASSETS o|--o{ PRODUCT_IMAGES : file
    MEDIA_ASSETS o|--o{ BANNERS : desktop
    MEDIA_ASSETS o|--o{ BANNERS : mobile
    MEDIA_ASSETS o|--o{ COLLECTIONS : cover
    COLLECTIONS ||--o{ COLLECTION_PRODUCTS : includes
    PRODUCTS ||--o{ COLLECTION_PRODUCTS : belongs
    SITE_SETTINGS {
        string key PK
        text value
        string value_type
    }
    PAGES {
        int id PK
        string slug UK
        string status
        text content
    }
    PRODUCT_VARIANTS {
        int id PK
        int product_id FK
        string sku UK
        int volume_ml
        int price_tyiyn
        int stock
    }
    MEDIA_ASSETS {
        int id PK
        string storage_key UK
        string thumbnail_key
        string checksum UK
    }
    STOCK_MOVEMENTS {
        int id PK
        int variant_id FK
        int quantity_delta
        int stock_before
        int stock_after
    }
~~~

site_settings.ui.logo_media_id — логическая ссылка на MediaAsset, проверяется сервисом, не физический FK. Page и настройки могут существовать самостоятельно.

## Группы таблиц

| Группа | Таблицы и правила |
|---|---|
| Учётные записи | users (role customer/admin, nullable admin_role), sessions (хеш токена, CSRF, срок) |
| Справочники | brands и categories (status, sort_order, SEO, ссылки медиа; отдельный логотип бренда), fragrance_families, fragrance_notes |
| Каталог | products (slug, статус, SEO, описание), product_variants (SKU, объём, цена, остаток, порог), product_images (путь, nullable media_asset_id, порядок, главная), product_notes (товар/нота/фаза) |
| Корзина | carts (гость или пользователь), cart_items (SKU, количество), favorites |
| Продажи | promo_codes, orders (суммы, доставка, идемпотентность, admin_notes), order_items (исторические снимки), order_status_history, promo_code_usages |
| Отзывы | reviews (оценка 1–5, moderation_status pending/published/hidden) |
| Новые таблицы | media_assets, stock_movements, audit_logs, site_settings, banners, collections, collection_products, pages |

Уникальны SKU и комбинация товар+объём, slug, а также checksum медиа. Частичный уникальный индекс не допускает двух главных изображений одного товара. Статус товара draft/published/archived согласуется с is_active в редакторе. Исторические FK OrderItem.variant_id могут быть NULL при удалении варианта на уровне схемы, но админские операции архивируют SKU и товары; складские записи имеют RESTRICT. Снимки заказа не редактируются через интерфейс, это бизнес-инвариант, а не универсальный SQL-триггер.

## Миграции

| Ревизия | Назначение |
|---|---|
| 1a9f1a06cadd | Исходные 19 таблиц |
| 90b2c4d6e8f0 | 8 новых таблиц, nullable FK медиа, SEO/статус, admin_role, admin_notes, порог склада; прежние админы становятся owner, неактивные товары archived |
| bd74a12c9e30 | Статус модерации отзывов, нормализация единственной главной фотографии, уникальный checksum |
| c82f1a6b3d49 (head) | Статусы, порядок, SEO для brands/categories, nullable FK обложки бренда; прежние записи published, порядок 0 |

Старые заказы не получают вымышленных складских движений. Старый path фотографий сохраняется. Миграции не перемещают БД/файлы. Перед изменением рабочей схемы остановите сервер и создайте резервную копию; проверяйте сначала на копии.

~~~bash
uv run --env-file .env alembic current
uv run --env-file .env alembic upgrade head
uv run --env-file .env alembic check
~~~

Для новой БД в data/ предварительно создайте каталог. Для QA используйте отдельный DATABASE_URL; тесты не используют рабочую elixir.db. См. [миграцию медиа](media-migration.md) и [резервное восстановление](backup-and-restore.md).
