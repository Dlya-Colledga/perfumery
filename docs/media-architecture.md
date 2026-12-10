# Архитектура медиатеки

Прежние изображения были связаны с /static/images/products и именами slug. Теперь пользовательские файлы отделены от кода: MEDIA_ROOT=data/media, MEDIA_URL=/media. В Git остаются исходники, атрибуция, manifest и favicon; растровые файлы, data/media и копии исключены.

~~~mermaid
flowchart LR
    U["Администратор"] --> A["admin_media / admin_products / admin_taxonomy"]
    A --> S["media.upload / replace_asset"]
    S --> V["Pillow: decode, verify, EXIF, WebP"]
    V --> F["MEDIA_ROOT: type/uuid.webp + thumbnails/uuid-thumb.webp"]
    S --> D[("media_assets")]
    D --> P["ProductImage / Brand / Category / Banner / Collection"]
    D --> R["GET MEDIA_URL/{storage_key}"]
    F --> R
    R --> B["Витрина и админка"]
~~~

## Модель

MediaAsset хранит ID, storage_key, thumbnail_key, original_name, mime_type, size_bytes, width, height, SHA-256 исходного файла (checksum), alt_text, asset_type, uploaded_by и timestamps. Уникальный checksum обеспечивает дедупликацию; это хеш загруженного оригинала, не хеш нормализованного WebP. Имена на диске генерируются случайно, не зависят от slug или исходного имени.

Ссылки: ProductImage.media_asset_id, Brand.logo_media_id и media_asset_id, Category.media_asset_id, Banner.media_asset_id и mobile_media_asset_id, Collection.media_asset_id; ui.logo_media_id — проверяемая логическая ссылка. Legacy ProductImage.path и Brand.logo_path сохранены. Page хранит текст, отдельного media FK нет. Новые записи используют MediaAsset; старые URL работают при наличии исходного файла.

## Запись и замена

- Максимум 5 000 000 байт и 24 млн исходных пикселей. Разрешены действительные JPEG, PNG, WebP, без анимации. Проверяется декодирование, EXIF-ориентация, удаляются метаданные, сохраняется WebP до 1600×1600 и миниатюра до 320×320.
- Ключи вида products/<uuid>.webp или thumbnails/<uuid>-thumb.webp; тип ограничен allowlist. safe_path проверяет формат, выход из каталога и символические ссылки. Запись через временный файл, fsync и replace.
- Сервис сериализует SQLite writers перед дедупликацией/проверкой связей. Новые файлы удаляются при rollback. Удаление физического файла выполняется после commit записи.
- POST /admin/media/{id}/replace вызывает replace_asset: новый ключ и миниатюра, тот же MediaAsset.id, все FK сохраняются. При rollback сохраняются прежние ключи и файлы; при commit удаляется прежняя физическая копия. Дубликат другого asset отклоняется.
- Удаление запрещено при любой FK-ссылке или логической ссылке логотипа. Отвязка фото товара не означает автоматическое удаление общей картинки.

## Отдача и обслуживание

GET /media/{storage_key} (или MEDIA_URL) проверяет safe_path, наличие ключа в MediaAsset и наличие файла. Возвращается image/webp с nosniff и Cache-Control; произвольные файлы, БД, backup и tmp не публикуются. /static остаётся для CSS/JS, favicon и legacy-фото.

Проверка missing/invalid/orphan выполняется через migrate_media --audit. Orphan — кандидат для ручной проверки; команда ничего не удаляет. Внезапное завершение процесса между файловыми и SQL-действиями может оставить осиротевшие файлы, поэтому не считать механизм полноценной распределённой транзакцией. Резервный ZIP включает зарегистрированные media и thumbnail, а не все файлы диска.

См. [перенос](media-migration.md), [лицензии](assets-credits.md), [копии](backup-and-restore.md).
