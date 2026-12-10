# Архитектура ÉLIXIR

Состояние кода на **10 декабря 2026 года**. Схема отражает текущий монолитный серверный сайт на FastAPI с HTML-шаблонами, а не планируемую микросервисную инфраструктуру.

## 1. Выбор архитектуры

Приложение построено на Python 3.12+, FastAPI (HTTP), Jinja2 (рендеринг), SQLAlchemy 2 (ORM), SQLite (хранение), Alembic (версии схемы). Pydantic Settings загружает настройки среды. На клиенте работает HTML/CSS, локальная копия HTMX и небольшой vanilla JS. Страницы доступны через обычные серверные GET/POST-запросы, а HTMX ускоряет обновление результатов каталога. Дополнительных frontend-сборщиков, SPA-фреймворков и внешних обязательных API нет.

Основной принцип: роутеры читают входные параметры и возвращают страницы; бизнес-правила оформления, статусов, корзины и рекомендаций вынесены в app/services. Это не абсолютное разделение — часть CRUD и управления профилем реализована непосредственно в роутерах, что следует учитывать при сопровождении.

## 2. Компонентная диаграмма (Component)

~~~mermaid
flowchart LR
    U["Браузер пользователя"]
    subgraph CLIENT["Клиент"]
      HTML["HTML / CSS"]
      HTMX["Локальный HTMX"]
      JS["Vanilla JS"]
    end
    subgraph SERVER["FastAPI / app"]
      MW["Middleware / dependencies"]
      PUB["Роутеры: public / auth / shop"]
      ADM["Роутер admin"]
      SVC["Сервисы: store / recommendations"]
      TPL["Jinja2-шаблоны"]
      ORM["SQLAlchemy 2 models"]
    end
    subgraph DATA["Локальные ресурсы"]
      DB[("SQLite")]
      FILES["app/static"]
      MIG["Alembic"]
      SEED["scripts.seed"]
    end
    U --> HTML
    HTML --> HTMX
    HTML --> JS
    HTMX --> MW
    HTML --> MW
    MW --> PUB
    MW --> ADM
    PUB --> SVC
    ADM --> SVC
    PUB --> TPL
    ADM --> TPL
    SVC --> ORM
    PUB --> ORM
    ADM --> ORM
    ORM --> DB
    MIG --> DB
    SEED --> ORM
    HTML --> FILES
~~~

## 3. Структура проекта

| Путь | Ответственность |
| --- | --- |
| app/main.py | Инициализация FastAPI, static, маршрутизаторы, middleware, обработка ошибок, /health |
| app/core/settings.py | Настройки из переменных среды и .env |
| app/core/database.py | Engine, SessionLocal, get_db; SQLite FK и unicode_lower |
| app/core/security.py | Хеширование Argon2, токены, подпись гостевых cookie |
| app/dependencies.py | CSRF, текущий пользователь, Jinja render, формат KGS |
| app/routers/public.py | Главная, каталог, карточка, бренды, подборщик |
| app/routers/auth.py | Регистрация, вход/выход, профиль/пароль |
| app/routers/shop.py | Корзина, промокод, checkout, заказы, избранное, отзывы |
| app/routers/admin.py | Администрирование и загрузка локальных WebP |
| app/services/store.py | Корзина, расчёты, промокод, транзакции заказов, отмена |
| app/services/recommendations.py | Детерминированное ранжирование ароматов |
| app/models.py | 19 ORM-таблиц |
| migrations/versions/ | Версия схемы Alembic |
| scripts/seed.py | Повторяемые демонстрационные данные |
| app/templates/ | HTML-шаблоны и макросы |
| app/static/ | Локальные CSS/JS, 52 фото товаров из The Met, editorial/category WebP, favicon, manifest и credits |
| tests/ | Unit/HTTP-тесты с временной БД |

## 4. Путь HTTP-запроса

Запрос браузера проходит через middleware, где определяется сессия, подписанная гостевая cookie и токен CSRF. Маршрут получает SQLAlchemy Session через Depends(get_db), выполняет чтение или вызывает сервис. HTML строится на сервере. Для изменяющих POST-форм проверяется CSRF. При обычном запросе возвращается целая страница; каталог может отдать фрагмент для HTMX при наличии HX-Request.

При создании заказа store.checkout() **самостоятельно открывает новую сессию**: выполняется BEGIN IMMEDIATE до чтения корзины и остатка. Это защищает SQLite от гонки двух писателей на одном остатке. Обновления заказа, остатков, использований промокода и очистки корзины подтверждаются одним commit.

## 5. Диаграмма последовательности (Sequence): оформление заказа

~~~mermaid
sequenceDiagram
    actor Customer as Покупатель
    participant Browser as Браузер
    participant Route as POST /checkout
    participant Service as store.checkout
    participant SQLite as SQLite
    Customer->>Browser: Подтверждает заказ
    Browser->>Route: Поля формы, cookie, CSRF, idempotency_key
    Route->>Route: Проверка авторизации, CSRF, полей
    Route->>Service: user_id и данные доставки
    Service->>SQLite: BEGIN IMMEDIATE
    Service->>SQLite: Найти заказ по idempotency_key
    alt Заказ уже существует у этого пользователя
        SQLite-->>Service: Сохранённый заказ
        Service-->>Route: Тот же номер заказа
    else Новый заказ
        Service->>SQLite: Прочитать корзину, цены, SKU, остатки, промокод
        alt Недостаток товара или пустая корзина
            Service-->>Route: Ошибка бизнес-правила / rollback
        else Товар доступен
            Service->>SQLite: Order + снимки OrderItem + история статуса
            Service->>SQLite: Уменьшить stock, записать использование промо
            Service->>SQLite: Очистить корзину, COMMIT
            Service-->>Route: Новый заказ
        end
    end
    Route-->>Browser: HTTP 303 /orders/{id}
    Browser-->>Customer: Страница своего заказа
~~~

## 6. Работа с данными и транзакциями

ORM использует целочисленные PK, SQLite FOREIGN KEY с PRAGMA foreign_keys=ON, уникальные индексы, CHECK и ограничения на статусы. Все цены, скидки и стоимость доставки целочисленные в тыйынах. История заказа содержит текстовые снимки позиции и денежные значения. В приложении снимки сохраняются при создании заказа, однако отдельного запрета UPDATE на OrderItem на уровне БД нет: неизменяемость является соглашением бизнес-логики, а не SQL-триггером.

При миграции используется команда alembic upgrade head; при первоначальном заполнении — scripts.seed, который не должен заменять изменения действующих записей.

## 7. Администратор и медиа

Админка ограничена серверной ролью. Доступны CRUD для справочников и каталога, состояния заказов, отзывы, ноты и промокоды. Загрузка фото принимает PNG, JPEG или WebP до 5 МБ, проверяет размер изображения, нормализует EXIF-поворот, уменьшает максимум до 1600×1600 и сохраняет WebP в app/static/images/products. Начальные 52 WebP подготовлены отдельно в `scripts/generate_assets.py` из исторических фото The Met (CC0); манифест `app/static/images/asset_sources.json` связывает каждый slug с музейным object ID. Seed по-прежнему создаёт только записи ProductImage.

## 8. Эксплуатационные ограничения

SQLite подходит для локальной демонстрации и небольшого сценария, но здесь нет измеренных SLO, полноценного мониторинга, отдельного очередного воркера, горизонтального масштабирования или интеграции настоящего платёжного шлюза. Анонимная подпись cookie может использовать временный ключ, если SESSION_SECRET не задан: после рестарта такие cookie перестают проходить проверку. Производственная настройка требует стабильного секрета, HTTPS и отдельного эксплуатационного аудита.

См. [database.md](database.md), [security.md](security.md) и [testing.md](testing.md).
