# Тестирование

Срез 10 декабря 2026 года. Все основные проверки выполнялись на отдельных SQLite и MEDIA_ROOT; рабочая `elixir.db` не менялась. Финальная интеграционная проверка завершена успешно, её результат отличается от промежуточных прогонов.

| Прогон | Подтверждённый результат |
|---|---|
| Исходный до расширения | 30 passed |
| Промежуточная интеграция | 14 passed, 1 warning |
| CSV: tests/test_catalog_csv.py | 9 passed, 1 warning; Ruff целевых файлов прошёл |
| Последующий прогон (до новых проверок) | 56 passed, по сообщению QA; браузерный результат отдельно |
| Финальный полный `uv run pytest -q` после обновления фактической БД и обработки favicon | **112 passed, 1 warning, 0 failed** |
| Заключительные security и публикационные регрессии (отдельный целевой прогон) | 24 passed, 1 warning; включены также в итоговые 107 |
| Отсутствующее legacy-фото и обновление галереи (отдельный целевой прогон) | 2 passed, 1 warning; включены также в итоговые 107 |
| Chromium, полный workflow администратора | 1 passed; создание товара, 2 фото и смена primary, SKU/склад, заказ, CMS/баннер, настройки, витрина |
| Chromium, 25 admin URL × 6 viewport | 1 passed, включая консоль браузера, media decode и горизонтальный overflow; после визуальных исправлений повторено успешно |
| Чистый source snapshot без SQLite, фотографий и `.env` | `uv sync --offline --frozen`, Alembic upgrade/check, два запуска seed, HTTP home/catalog/login/placeholder: passed |
| Alembic на согласованной копии старой БД | `upgrade head` и `check`: passed, 52 товара / 52 ссылки на фото / 4 заказа сохранены |
| Media CLI на временных корректных данных | 52 фото → 52 MediaAsset + 104 WebP, SHA256/идемпотентность/backup/audit: passed |
| Media CLI на копии текущей БД | Применение **безопасно заблокировано**: отсутствуют 52 исходных WebP; БД и фото не изменены |

Единственное предупреждение полного набора — `StarletteDeprecationWarning` о переходе FastAPI TestClient с `httpx` на `httpx2`. Это не падение теста. Числа отдельных прогонов нельзя складывать: наборы пересекаются. Финальная полная проверка, включая повторное открытие страниц на актуальной схеме и favicon, завершилась `112 passed`.

## Изоляция

tests/conftest.py создаёт SQLite в pytest tmp_path, устанавливает DATABASE_URL, очищает кэш настроек, применяет Alembic head и перенастраивает SessionLocal; затем восстанавливает прежний bind. Media/backup тесты используют tmp_path. Playwright запускает отдельный локальный uvicorn с мигрированной и заполненной временной БД и тестовыми паролями. Никогда не подставляйте рабочую БД в тесты. Для ручной проверки также задавайте отдельные каталоги медиа и копий.

~~~bash
uv sync --frozen
uv run ruff check .
uv run ruff format --check app scripts tests
uv run pytest -q
uv run pytest -q tests/test_admin_workflows.py tests/test_media_overhaul.py tests/test_catalog_csv.py tests/test_cms.py tests/test_dashboard_overhaul.py
uv run pytest -q tests/test_browser_e2e.py tests/test_dashboard_overhaul.py
uv run pytest -q tests/test_admin_browser_e2e.py tests/test_security_overhaul.py tests/test_publication_invariants.py tests/test_media_migration_e2e.py
~~~

При отсутствии браузера установите Chromium: `uv run playwright install chromium`. Не считать skipped успешной проверкой браузера. Для скриншотов админки: `ELIXIR_ADMIN_QA_SCREENSHOTS=.qa-admin-screenshots uv run pytest -q tests/test_admin_browser_e2e.py::test_admin_all_sections_responsive`. Генерируются 50 PNG (390 и 1440 px, 25 страниц); каталог исключён из Git. Существующий `ELIXIR_QA_SCREENSHOTS` применяется к витринным E2E.

## Что проверяют тесты

| Файл | Покрытие |
|---|---|
| test_store_http.py | Сессия/CSRF, корзина гостя, checkout, повтор запроса, отмена, демо-оплата |
| test_access_and_filters.py | IDOR, внешнее Origin, подмена цен, фильтры, throttling, production настройки |
| test_quote_integrity.py | Изменение цены, замена SKU, конкуренция за скидку |
| test_admin_and_commerce.py | CRUD, фото, промокоды, отзыв после доставки, последняя единица товара |
| test_recommendations.py / test_security_tokens.py | Алгоритм и подпись cookie |
| test_admin_workflows.py | Экраны, редактор, первичное фото, склад, настройки, роли, блокировки, архив/повреждение |
| test_media_overhaul.py | Дедупликация, откат, невалидный файл, повторяемая миграция, защита ссылок, traversal, placeholder и обновление галереи при замене |
| test_media_migration_e2e.py | CLI preflight, миграция/backup/идемпотентность, отказ при повреждениях, аудит |
| test_catalog_csv.py | Предпросмотр/применение, ID, Decimal, CSRF и роли, replay/tamper, лимиты, формулы, устаревшая копия, публикация, roundtrip |
| test_cms.py | Публикация и даты, опасные ссылки, экранирование Markdown |
| test_dashboard_overhaul.py | Периоды и нулевые дни, поиск и роли, browser shell |
| test_admin_taxonomy.py | Статусы, архив, SEO, медиа брендов и категорий без потери FK |
| test_publication_invariants.py | Запрет удаления последнего SKU/фото опубликованного товара, канонические пути, массовая смена категории |
| test_security_overhaul.py | Unicode/HMAC/CSRF, контролируемый доступ к ZIP и фото, защита от XSS, публикационные фильтры |
| test_admin_browser_e2e.py | Реальные действия админки и 25 admin URL × 6 разрешений, скриншоты |
| test_runtime_upgrade.py | Наличие site_settings, HTTP-маршруты, favicon SVG, понятный отказ в запуске на не-мигрированной базе |
| test_browser_e2e.py | Витрина, действия, desktop/mobile; 360×800, 390×844, 768×1024, 1024×768, 1440×900, 1920×1080 |

## Отдельная проверка миграции

~~~bash
mkdir -p data/tmp
DATABASE_URL=sqlite:///./data/tmp/qa.sqlite3 MEDIA_ROOT=data/tmp/media BACKUP_ROOT=data/tmp/backups uv run alembic upgrade head
DATABASE_URL=sqlite:///./data/tmp/qa.sqlite3 MEDIA_ROOT=data/tmp/media BACKUP_ROOT=data/tmp/backups uv run alembic check
~~~

Используйте новое имя файла для каждого чистого прогона. Проверка обновления старой схемы сначала выполнялась на копии SQLite. Затем 10.12.2026 после создания резервной копии под `data/backups/` обновлена непосредственно конфигурированная `.env` база `elixir-fictional.db` до `c82f1a6b3d49` с сохранением всех записей; `alembic check` прошёл. Отдельная исходная `elixir.db` осталась без изменений. Проверка фото: generate_assets --verify только при локально подготовленных иллюстрациях; чистый клон не содержит растровые файлы. База `elixir.db` ссылается на 52 отсутствующих оригинала; сопоставление с другими 52 WebP из демокаталога недопустимо. До восстановления исходников витрина показывает SVG-заполнитель, SQL-пути сохраняются. Для миграции/restore см. соответствующие руководства и [admin-acceptance.md](admin-acceptance.md), [GATES.md](../GATES.md).
