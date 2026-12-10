# Медиа, происхождение и лицензии ÉLIXIR

Реестр проверен **10 декабря 2026 года** по файлам [asset_sources.json](../app/static/images/asset_sources.json), [ATTRIBUTION.md](../app/static/images/ATTRIBUTION.md) и генератору [scripts/generate_assets.py](../scripts/generate_assets.py). **Бренды и названия 52 ароматов вымышлены; изображения — обработанные фотографии исторических флаконов из The Metropolitan Museum of Art.** Они представляют художественный образ товара, а не реально продающийся флакон или официальную фотографию производителя. Это **фотографические музейные источники, не AI-генерация**.

## 1. Инвентаризация локальных ресурсов

| Материал | Файлы | Происхождение / назначение |
| --- | --- | --- |
| Фотографии каталога | **52** `app/static/images/products/{slug}.webp` | Уникальный исторический фотоисточник для каждого вымышленного аромата |
| Редакционные изображения | **3** `hero-editorial.webp`, `ritual.webp`, `gift-editorial.webp` | The Met; третье изображение — коллаж из трёх фото |
| Иллюстрации категорий | **3** `categories/women.webp`, `men.webp`, `unisex.webp` | The Met, привязка к объектам в manifest |
| Favicon | **1** `app/static/images/favicon.svg` | SVG, созданный генератором проекта; буква É на тёмном фоне |
| Контактный лист для QA | `app/static/images/_sheets/product-contact-sheet.webp` | Сводная визуализация 52 товаров; служебный файл |
| Исходные снимки | `app/static/images/_sources/{object_id}.jpg` | Локальный кэш исторических фотографий из источников манифеста |
| Стили | `app/static/css/storefront.css`, `admin.css` | Файлы проекта, собственная вёрстка |
| JS проекта | `app/static/js/storefront.js`, `admin.js` | Файлы проекта |
| HTMX | `app/static/js/htmx.min.js` | Сторонняя библиотека, текст лицензии **Zero-Clause BSD (0BSD)** в `app/static/js/htmx.LICENSE.txt` |
| Локальные шрифты | `app/static/fonts/` отсутствует | Используются системные Georgia / Arial / Helvetica; лицензируемые внешние шрифты не подключаются |

**Количество:** 58 WebP, которые используются как иллюстрации сайта (52 товара + 3 editorial + 3 категории), плюс отдельный контактный лист WebP, то есть 59 WebP в полном локальном дереве. Эта арифметика отделяет снимки для пользователя от вспомогательного файла QA. Файлы проверяются командой `uv run python -m scripts.generate_assets --verify`.

## 2. Происхождение и права

Манифест указывает **52 самостоятельных museum object ID** с URL объекта, исходным URL изображения, историческим названием, датой, музейным кредитом и меткой `license: "CC0-1.0"`. Для всех 52 записей источник — `The Metropolitan Museum of Art`. [Правила The Met Open Access](https://www.metmuseum.org/hubs/open-access) и [Creative Commons CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/) объясняют использование фотографий общественного достояния. В проекте зафиксирована публичная атрибуция **каждого объекта** в [app/static/images/ATTRIBUTION.md](../app/static/images/ATTRIBUTION.md).

Изображения изменены генератором: уменьшение и кадрирование, лёгкая цветокоррекция, фоновое заполнение для вертикального кадра, коллаж для подарочной секции. Музей **не связан с вымышленными марками ÉLIXIR и не рекламирует их**; в документации и пользовательском интерфейсе нельзя представлять исторические артефакты как реальные товарные флаконы. CC0 относится к исходным музейным материалам согласно манифесту, а не автоматически ко всему коду, текстам или брендингу сайта.

## 3. Привязка 52 локальных товаров к The Met

Следующая таблица сформирована из [asset_sources.json](../app/static/images/asset_sources.json), а не из предположений об изображениях. Все ссылки ведут к отдельным страницам объектов The Met. Для полного названия и кредитов источника используйте [ATTRIBUTION.md](../app/static/images/ATTRIBUTION.md).

| Файл товара (`products/`) | The Met object ID | Название исходного объекта |
| --- | ---: | --- |
| `elune-brume-argent.webp` | [2171](https://www.metmuseum.org/art/collection/search/2171) | Perfume Bottle |
| `elune-rosee-blanche.webp` | [5592](https://www.metmuseum.org/art/collection/search/5592) | Perfume Bottle |
| `elune-jardin-serein.webp` | [193755](https://www.metmuseum.org/art/collection/search/193755) | Scent bottle |
| `elune-velours-iris.webp` | [239755](https://www.metmuseum.org/art/collection/search/239755) | Glass perfume bottle |
| `aube-premiere.webp` | [195101](https://www.metmuseum.org/art/collection/search/195101) | Scent bottle |
| `aube-horizon-azur.webp` | [201695](https://www.metmuseum.org/art/collection/search/201695) | Perfume bottle |
| `aube-petales-soie.webp` | [5594](https://www.metmuseum.org/art/collection/search/5594) | Perfume Bottle |
| `aube-matin-rose.webp` | [195095](https://www.metmuseum.org/art/collection/search/195095) | Scent bottle |
| `velours-ambre-imperiale.webp` | [204953](https://www.metmuseum.org/art/collection/search/204953) | Perfume bottle |
| `velours-echo-lavande.webp` | [187363](https://www.metmuseum.org/art/collection/search/187363) | Perfume bottle |
| `velours-mandarine-vive.webp` | [248990](https://www.metmuseum.org/art/collection/search/248990) | Glass perfume bottle |
| `velours-nuit-amande.webp` | [825830](https://www.metmuseum.org/art/collection/search/825830) | Perfume bottle |
| `aurum-elan.webp` | [193785](https://www.metmuseum.org/art/collection/search/193785) | Scent bottle |
| `aurum-cafe-obscur.webp` | [205330](https://www.metmuseum.org/art/collection/search/205330) | Scent bottle |
| `aurum-clarte-verte.webp` | [7335](https://www.metmuseum.org/art/collection/search/7335) | Scent Bottle |
| `aurum-nocturne-cardamome.webp` | [239779](https://www.metmuseum.org/art/collection/search/239779) | Glass perfume bottle |
| `lumiere-cuir-minuit.webp` | [239746](https://www.metmuseum.org/art/collection/search/239746) | Glass perfume bottle |
| `lumiere-bois-ebene.webp` | [245675](https://www.metmuseum.org/art/collection/search/245675) | Glass perfume bottle |
| `lumiere-riviera-neroli.webp` | [202176](https://www.metmuseum.org/art/collection/search/202176) | Vase with cover (vase à flacon) (one of a pair) |
| `lumiere-tabac-sucre.webp` | [5590](https://www.metmuseum.org/art/collection/search/5590) | Perfume Bottle |
| `fleur-eclat-safran.webp` | [239775](https://www.metmuseum.org/art/collection/search/239775) | Glass perfume bottle |
| `fleur-or-liquide.webp` | [239777](https://www.metmuseum.org/art/collection/search/239777) | Glass perfume bottle |
| `fleur-eau-celeste.webp` | [239768](https://www.metmuseum.org/art/collection/search/239768) | Glass perfume bottle |
| `fleur-oud-de-soie.webp` | [203667](https://www.metmuseum.org/art/collection/search/203667) | Scent bottle |
| `nuit-ete-dore.webp` | [239780](https://www.metmuseum.org/art/collection/search/239780) | Marbled glass perfume bottle |
| `nuit-eau-nomade.webp` | [245340](https://www.metmuseum.org/art/collection/search/245340) | Glass perfume bottle |
| `nuit-sable-minuit.webp` | [193786](https://www.metmuseum.org/art/collection/search/193786) | Scent bottle |
| `nuit-toile-blanche.webp` | [5591](https://www.metmuseum.org/art/collection/search/5591) | Perfume Bottle |
| `oris-santal-aube.webp` | [7330](https://www.metmuseum.org/art/collection/search/7330) | Scent Bottle |
| `oris-page-treize.webp` | [186312](https://www.metmuseum.org/art/collection/search/186312) | Blue-colored flacon de poche decorated with lion rampant and enflamed cross potant |
| `oris-rose-bois.webp` | [187242](https://www.metmuseum.org/art/collection/search/187242) | Scent bottle |
| `oris-the-minuit.webp` | [194232](https://www.metmuseum.org/art/collection/search/194232) | Scent bottle |
| `seve-feuille-figue.webp` | [186437](https://www.metmuseum.org/art/collection/search/186437) | Scent bottle |
| `seve-fleur-soir.webp` | [193787](https://www.metmuseum.org/art/collection/search/193787) | Scent bottle |
| `seve-rosier-clair.webp` | [187241](https://www.metmuseum.org/art/collection/search/187241) | Scent bottle |
| `seve-bois-calme.webp` | [186438](https://www.metmuseum.org/art/collection/search/186438) | Scent bottle |
| `vespera-sel-sauge.webp` | [239750](https://www.metmuseum.org/art/collection/search/239750) | Glass perfume bottle |
| `vespera-pivoine-douce.webp` | [203629](https://www.metmuseum.org/art/collection/search/203629) | Scent bottle |
| `vespera-poire-automne.webp` | [195100](https://www.metmuseum.org/art/collection/search/195100) | Scent bottle |
| `vespera-myrrhe-hiver.webp` | [199377](https://www.metmuseum.org/art/collection/search/199377) | Scent bottle |
| `arome-aventurier.webp` | [208543](https://www.metmuseum.org/art/collection/search/208543) | Blue-colored flacon de poche decorated with fleur de lys, hearts and roses |
| `arome-cime-argent.webp` | [7332](https://www.metmuseum.org/art/collection/search/7332) | Scent Bottle |
| `arome-sous-bois-vert.webp` | [7333](https://www.metmuseum.org/art/collection/search/7333) | Scent Bottle |
| `arome-promesse-ivoire.webp` | [207124](https://www.metmuseum.org/art/collection/search/207124) | Scent bottle |
| `loriente-eclat-cannelle.webp` | [186311](https://www.metmuseum.org/art/collection/search/186311) | Blue-colored flacon de poche decorated with fleur de lys and hearts |
| `loriente-douce-tentation.webp` | [196115](https://www.metmuseum.org/art/collection/search/196115) | Scent bottle |
| `loriente-ombre-cacao.webp` | [202177](https://www.metmuseum.org/art/collection/search/202177) | Vase with cover (vase à flacon) (one of a pair) |
| `loriente-fleur-rebelle.webp` | [193760](https://www.metmuseum.org/art/collection/search/193760) | Scent bottle holder |
| `solis-miroir-dore.webp` | [7331](https://www.metmuseum.org/art/collection/search/7331) | Scent Bottle |
| `solis-fumee-sacree.webp` | [200441](https://www.metmuseum.org/art/collection/search/200441) | Scent bottle |
| `solis-voie-velours.webp` | [186501](https://www.metmuseum.org/art/collection/search/186501) | Flask or flacon |
| `solis-lys-honneur.webp` | [200877](https://www.metmuseum.org/art/collection/search/200877) | Flaçon prize |

## 4. Редакционные изображения, категории и SVG

| Путь | The Met ID | Подготовка |
| --- | --- | --- |
| `app/static/images/hero-editorial.webp` | [186501](https://www.metmuseum.org/art/collection/search/186501) | Кадрирование и цветокоррекция |
| `app/static/images/ritual.webp` | [193755](https://www.metmuseum.org/art/collection/search/193755) | Кадрирование и цветокоррекция |
| `app/static/images/gift-editorial.webp` | [5592](https://www.metmuseum.org/art/collection/search/5592), [195101](https://www.metmuseum.org/art/collection/search/195101), [203667](https://www.metmuseum.org/art/collection/search/203667) | Коллаж из трёх кадров |
| `app/static/images/categories/women.webp` | [187241](https://www.metmuseum.org/art/collection/search/187241) | Кадрирование и цветокоррекция |
| `app/static/images/categories/men.webp` | [186438](https://www.metmuseum.org/art/collection/search/186438) | Кадрирование и цветокоррекция |
| `app/static/images/categories/unisex.webp` | [2171](https://www.metmuseum.org/art/collection/search/2171) | Кадрирование и цветокоррекция |
| `app/static/images/favicon.svg` | — | Оригинальный SVG, созданный кодом генератора |

## 5. Воспроизведение и проверки

Генератор не используется для создания виртуальных «флаконов нейросетью». Он преобразует фотографии из The Met. Команды из корня проекта:

~~~bash
# Проверить существующие локальные WebP без перезаписи
uv run python -m scripts.generate_assets --verify

# Воспроизвести WebP из уже скачанного локального кэша JPG
uv run python -m scripts.generate_assets --offline

# Скачать недостающие исходники из зафиксированных URL и подготовить изображения
uv run python -m scripts.generate_assets
~~~

Для второго и третьего вариантов нужна операция записи в `app/static/images`; это генерация ресурсов, а не часть обычного запуска магазина. `--verify` проверяет, что каждый файл открывается через Pillow, имеет формат WebP и достаточное разрешение, что 52 товара имеют разные хеши, а favicon присутствует. Исходники фиксируются в манифесте; не заменяйте фотографии без обновления object ID, лицензии, ссылки и реестра.

**Фактическая проверка каталога:** сопоставлены 52 slug из `scripts.seed.SCENTS` и 52 записи манифеста (полное совпадение), 52 product WebP физически существуют, ссылки на 52 исходных объекта заполнены, 3 редакционных и 3 категорийных WebP присутствуют; favicon существует. **После завершения обновления ресурсов команда `uv run python -m scripts.generate_assets --verify` успешно завершилась сообщением `VERIFIED 58 WebP images, 52 unique product files + favicon.svg`.** При параллельной записи файлов промежуточный запуск Pillow временно выявлял неготовое изображение; итоговый успешный запуск подтверждает состояние после завершения генерации.

## 6. Отдельные скриншоты для документации

Шесть QA-скриншотов подготовлены локально в `docs/screenshots/`; по решению владельца проекта фотографии и скриншоты исключены из Git. Их отсутствие в клоне ожидаемо. Для восстановления изображений товара используйте генератор выше; для повторного браузерного аудита — `tests/test_browser_e2e.py`.

См. [README](../README.md), [testing.md](testing.md), [requirements.md](requirements.md).
