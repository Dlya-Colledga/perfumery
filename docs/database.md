# Модель данных и миграции ÉLIXIR

Источник истины — [app/models.py](../app/models.py), [миграция 1a9f1a06cadd](../migrations/versions/1a9f1a06cadd_initial_commerce_schema.py) и [scripts/seed.py](../scripts/seed.py). Состояние на 10 декабря 2026 года: **19 таблиц**.

## 1. Состав таблиц

| Таблица | Назначение | Ключевые свойства и ограничения |
| --- | --- | --- |
| users | Пользователи и роли | email уникальный (SQLite NOCASE), password_hash, role customer/admin, is_active |
| sessions | Серверные сессии | уникальный token_hash, user_id, csrf_token, expires_at |
| brands | Парфюмерные бренды | уникальные slug, name |
| categories | Категории | уникальные slug, name |
| fragrance_families | Семейства ароматов | уникальные slug, name |
| fragrance_notes | Отдельные ноты | уникальные slug, name |
| products | Карточки ароматов | brand_id/category_id/family_id, intensity 1–5, gender, active/featured |
| product_variants | Конкретные SKU | уникальный sku, уникальный (product_id, volume_ml), цена >0, stock >=0 |
| product_images | Ссылки на локальные изображения | path, alt_text, сортировка, признак основной |
| product_notes | Пирамида аромата | составной PK (product_id, note_id, phase), phase top/heart/base |
| carts | Гостевые/пользовательские корзины | ровно один владелец: user_id XOR guest_token, promo_code_id |
| cart_items | Позиции корзины | уникальная пара cart_id/variant_id, количество 1–99 |
| favorites | Избранное | составной PK user_id/product_id |
| orders | Заказы | владелец, статусы, адрес/контакты, суммы, снимок промокода, idempotency_key |
| order_items | Исторические позиции | снимки названия/бренда/SKU/объёма/цены/скидки |
| order_status_history | События изменения статуса | old_status, new_status, actor, created_at |
| reviews | Отзывы | уникальная пара user_id/product_id, рейтинг 1–5, is_approved |
| promo_codes | Правила скидок | percent/fixed, порог, сроки, общий/личный лимит, used_count |
| promo_code_usages | Учтённые активации | промокод, пользователь, заказ, сумма скидки; order_id уникален |

Физическое удаление связанных записей ограничивается FK, мягкое удаление товаров и SKU реализуется через is_active. Ссылки на пользователя или SKU могут быть NULL в истории заказа, тогда как текстовые снимки остаются.

## 2. Диаграмма сущностей (ER)

~~~mermaid
erDiagram
    USERS ||--o{ SESSIONS : owns
    USERS o|--o{ CARTS : owns
    USERS o|--o{ ORDERS : places
    USERS ||--o{ FAVORITES : saves
    USERS ||--o{ REVIEWS : writes
    USERS o|--o{ PROMO_CODE_USAGES : redeems
    BRANDS ||--o{ PRODUCTS : produces
    CATEGORIES ||--o{ PRODUCTS : groups
    FRAGRANCE_FAMILIES o|--o{ PRODUCTS : classifies
    PRODUCTS ||--o{ PRODUCT_VARIANTS : offers
    PRODUCTS ||--o{ PRODUCT_IMAGES : displays
    PRODUCTS ||--o{ PRODUCT_NOTES : contains
    FRAGRANCE_NOTES ||--o{ PRODUCT_NOTES : included
    PRODUCTS ||--o{ FAVORITES : saved
    PRODUCTS ||--o{ REVIEWS : rated
    CARTS ||--o{ CART_ITEMS : contains
    PRODUCT_VARIANTS ||--o{ CART_ITEMS : selected
    PRODUCT_VARIANTS o|--o{ ORDER_ITEMS : archived_from
    ORDERS ||--|{ ORDER_ITEMS : snapshots
    ORDERS ||--o{ ORDER_STATUS_HISTORY : transitions
    PROMO_CODES o|--o{ CARTS : proposed
    PROMO_CODES o|--o{ ORDERS : applied
    PROMO_CODES ||--o{ PROMO_CODE_USAGES : recorded
    ORDERS ||--o| PROMO_CODE_USAGES : redemption
    USERS {
      int id PK
      string email UK
      string password_hash
      string role
    }
    SESSIONS {
      int id PK
      int user_id FK
      string token_hash UK
      datetime expires_at
    }
    BRANDS {
      int id PK
      string slug UK
      string name
    }
    CATEGORIES {
      int id PK
      string slug UK
    }
    FRAGRANCE_FAMILIES {
      int id PK
      string slug UK
    }
    FRAGRANCE_NOTES {
      int id PK
      string slug UK
    }
    PRODUCTS {
      int id PK
      int brand_id FK
      int category_id FK
      int family_id FK
      string slug UK
    }
    PRODUCT_VARIANTS {
      int id PK
      int product_id FK
      string sku UK
      int volume_ml
      int price_tyiyn
      int stock
    }
    PRODUCT_IMAGES {
      int id PK
      int product_id FK
      string path
    }
    PRODUCT_NOTES {
      int product_id PK,FK
      int note_id PK,FK
      string phase PK
    }
    CARTS {
      int id PK
      int user_id FK
      string guest_token
      int promo_code_id FK
    }
    CART_ITEMS {
      int id PK
      int cart_id FK
      int variant_id FK
      int quantity
    }
    FAVORITES {
      int user_id PK,FK
      int product_id PK,FK
    }
    ORDERS {
      int id PK
      int user_id FK
      string status
      int subtotal_tyiyn
      int discount_tyiyn
      int total_tyiyn
      string idempotency_key UK
    }
    ORDER_ITEMS {
      int id PK
      int order_id FK
      int variant_id FK
      string sku
      int unit_price_tyiyn
      int line_total_tyiyn
    }
    ORDER_STATUS_HISTORY {
      int id PK
      int order_id FK
      string old_status
      string new_status
    }
    REVIEWS {
      int id PK
      int user_id FK
      int product_id FK
      int rating
    }
    PROMO_CODES {
      int id PK
      string code UK
      string discount_type
      int discount_value
      int used_count
    }
    PROMO_CODE_USAGES {
      int id PK
      int promo_code_id FK
      int order_id FK
      int user_id FK
    }
~~~

Примечание: Mermaid показывает важнейшие связи и поля, а полный состав колонок/индексов содержится в SQLAlchemy и Alembic. Символы PK, FK, UK означают первичный, внешний и уникальный ключ. Нота может встречаться в верхней, сердечной и базовой частях пирамиды.

## 3. Денежная схема и неизменность истории

Название денежного поля в коде — price_tyiyn (а для заказа subtotal_tyiyn, discount_tyiyn, delivery_fee_tyiyn, total_tyiyn). Значение 1 250 сом хранится как **125000** тыйынов. Предварительная сумма получается суммой price_tyiyn × quantity; скидка округляется целочисленным делением, доставка прибавляется после скидки. В БД действует CHECK:

~~~text
total_tyiyn = subtotal_tyiyn - discount_tyiyn + delivery_fee_tyiyn
line_total_tyiyn = quantity * unit_price_tyiyn - discount_tyiyn
~~~

После оформления OrderItem сохраняет атрибуты даже при изменении текущего товара. Отдельного триггера неизменяемости истории **нет**; защита обеспечивается тем, что обычный магазин не редактирует сохранённые позиции. Запрет изменения на уровне БД — возможное дальнейшее усиление.

## 4. Статусы, целостность и индексы

Статусы заказов: pending, confirmed, processing, shipped, delivered, cancelled. Переходы определены в app/services/store.py. SQLite CHECK и внешний код обеспечивают валидные значения; корректность последовательности проверяет сервис. Статусы оплаты: demo_pending, demo_paid, cash_on_delivery; они не подразумевают банковскую транзакцию.

Ключевые индексы: product_variants.sku, products.slug, users.email, orders.idempotency_key, sessions.token_hash, уникальный cart_items(cart_id,variant_id), orders(user_id,created_at), orders(status,created_at), products(is_active,category_id,brand_id). При подключении SQLite включаются foreign_keys=ON и busy_timeout=30000. Unicode-поиск обслуживает функция unicode_lower().

## 5. Создание и обновление базы

Из корня проекта:

~~~bash
uv sync
uv run alembic upgrade head
uv run python -m scripts.seed
uv run alembic current
uv run alembic check
~~~

Структуру базы создаёт **Alembic**. Метод Base.metadata.create_all() для обычного запуска не используется. Если DATABASE_URL указывает на другой SQLite-файл, миграция и seed должны выполняться с одним и тем же значением переменной. Для тестов применяется отдельная временная SQLite-база через fixture tests/conftest.py.

## 6. Начальное заполнение и повторный запуск

В scripts/seed.py описаны 13 авторских брендов, 52 аромата, 104 SKU (50 и 100 мл), 83 ноты, 312 связей нот, 4 демо-клиента, 20 отзывов, 4 заказа и 3 промокода. Создание администратора включается только при ELIXIR_ADMIN_PASSWORD длиной от 12 символов; пароль хешируется Argon2id.

Seed ищет существующие строки по естественным ключам (например, slug, SKU, email и idempotency_key) и сохраняет ранее изменённые цены/остатки/историю. Для существующих пользователей не восстанавливает удалённые избранные, корзины и отзывы. Первоначальные заказы уменьшают остатки только один раз. Seed создаёт записи product_images с ожидаемыми путями, **не сами файлы фотографий**; 52 локальных WebP подготовлены отдельным `scripts/generate_assets.py` из The Met Open Access (CC0). Наличие и целостность изображений подтверждаются командой `uv run python -m scripts.generate_assets --verify`; соответствия ID и slug — в [реестре](assets-credits.md).

## 7. Проверка целостности

~~~sql
PRAGMA foreign_keys;
PRAGMA integrity_check;
PRAGMA foreign_key_check;
~~~

В PostgreSQL-специфичных возможностях приложение не нуждается; текущая миграция ориентирована на SQLite. Процесс резервного копирования, восстановление после повреждения и масштабная конкурентная нагрузка не автоматизированы.
