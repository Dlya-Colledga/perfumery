# Перенос старых фотографий

Скрипт scripts.migrate_media выполняет явный перенос ссылок ProductImage из /static/images/products/ в MediaAsset. Он не переносит файл БД, не удаляет legacy-фото и не запускается автоматически при старте сервера. Сначала применяются миграции схемы до head c82f1a6b3d49 (включая 90b2c4d6e8f0 и bd74a12c9e30).

## Подготовка

Остановите сервер и другие writers. Сначала выполните всё на копии: используйте согласованную копию SQLite (SQLite Backup API), отдельный MEDIA_ROOT/BACKUP_ROOT и сохраните исходные фотографии. Например, если рабочий путь — elixir.db:

~~~bash
mkdir -p data/tmp
uv run python -c 'import sqlite3; from pathlib import Path; src=sqlite3.connect(Path("elixir.db").resolve().as_uri()+"?mode=ro", uri=True); dst=sqlite3.connect("data/tmp/migration-test.db"); src.backup(dst); dst.close(); src.close()'
DATABASE_URL=sqlite:///./data/tmp/migration-test.db MEDIA_ROOT=data/tmp/media BACKUP_ROOT=data/tmp/backups uv run alembic upgrade head
~~~

Используйте новое имя копии при повторном эксперименте. Проверьте расположение исходных файлов. Чистый клон Git содержит только favicon и атрибуцию, поэтому старые файлы должны быть отдельно восстановлены из локальной копии или подготовлены по [реестру](assets-credits.md). Генератор воспроизводит демонстрационные материалы, но не восстанавливает ваши собственные фотографии.

### Фактическая инвентаризация существующей установки — 10 декабря 2026

В рабочей `elixir.db` обнаружены **52 исходные записи ProductImage** со ссылками на реальные брендовые товары (например, `dior-sauvage.webp`, `chanel-no-5.webp`), но **ни одного из этих 52 файлов нет** в `app/static/images/products/`. Вместо них локально присутствуют 52 WebP для **другого, вымышленного демонстрационного каталога** (`arome-...`, `aube-...` и др.). Они не являются заменой фотографий существующих товаров.

- На согласованной копии реальной БД `dry-run`, `--apply` и повторный `--apply` дали 52 ошибки отсутствующих исходников, 0 перенесённых записей. Preflight безопасно остановил миграцию до создания медиа и резервных файлов.
- На отдельном, корректно укомплектованном временном каталоге успешно перенесены 52 фото и создано 104 производных WebP (основные и миниатюры), проверены SHA-256, идемпотентность, backup, FK и media audit.
- **Рабочая БД и изображения не изменялись.** Для переноса существующей установки необходимо восстановить именно отсутствующие оригиналы с ожидаемыми именами из своей резервной копии или подготовить проверенную сопоставительную ведомость. Привязка фотографий по порядку строк, схожести количества или произвольным SKU недопустима.
- Пока оригиналы отсутствуют, витрина и административные списки показывают локальный SVG-заполнитель вместо HTTP 404 для отсутствующих legacy-файлов. Ссылки `product_images.path` в самой базе сохраняются без изменений для корректного будущего переноса.

## Dry-run (по умолчанию)

~~~bash
uv run python -m scripts.migrate_media --database data/tmp/migration-test.db --legacy-root app/static/images/products --media-root data/tmp/media --backup-root data/tmp/backups --report data/tmp/media-dry-run.json
~~~

JSON содержит migrated (кандидаты с ID/path/sha256), skipped и errors. При dry-run название migrated означает успешно проверенные кандидаты, а applied=false — записи и фото не изменены. Уже связанные с MediaAsset фото и пути вне legacy-префикса пропускаются. Недоступный файл, неподходящий формат или путь попадает в errors; исправьте причину.

## Apply

Только при отсутствии ошибок повторите команду с --apply:

~~~bash
uv run python -m scripts.migrate_media --database data/tmp/migration-test.db --legacy-root app/static/images/products --media-root data/tmp/media --backup-root data/tmp/backups --report data/tmp/media-applied.json --apply
~~~

Скрипт сначала создаёт SQLite-копию вида migration-test-media-<timestamp>.db в указанном backup-root. Затем нормализует файлы через медиасервис, присваивает media_asset_id, сохраняет legacy path и фиксирует транзакцию. Отчёт содержит applied и backup. Повторный запуск пропускает уже связанные фото. Эта копия БД не является полноценным ZIP с медиа; для полного восстановления используйте [резервирование](backup-and-restore.md). Держите каталог копий приватным.

## Аудит

~~~bash
uv run python -m scripts.migrate_media --database data/tmp/migration-test.db --media-root data/tmp/media --audit --report data/tmp/media-audit.json
~~~

missing — отсутствующие зарегистрированные файлы; invalid — недопустимые ключи; orphan — незарегистрированные WebP с допустимыми ключами. Audit только читает, не удаляет; несовместим с --apply. При ошибках/invalid/missing CLI возвращает ненулевой код. Убедитесь в доступности карточек и миниатюр, сохранности заказов и исходных файлов. Лишь после проверки копии можно повторить на рабочей БД с явными правильными путями, новой резервной копией и остановленным сервером. Не удаляйте legacy-фото до проверки всех оставшихся ссылок.
