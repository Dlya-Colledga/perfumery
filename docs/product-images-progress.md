# Прогресс замены фотографий товаров

Исходная проверка: `50906d7`, база `elixir-fictional.db`, 52 товара / 13 брендов.
Пять существующих фотографий визуально проверены и сохранены. Общая заглушка: MediaAsset 3,
`Без названия326_20261208225424.png`; исходная SHA-256:
`46b6e4ac81203ce7a08b2118d30fa20cc9f5f1523518d82ef521db7705d482e4`.
Подробные ID, объёмы, связи, имена и контрольные суммы: [image_inventory.json](../data/catalog/image_inventory.json).

## Сводка

- Всего товаров: 52
- Существующие фотографии: 5 товаров
- Новые опубликованные фотографии: 19
- Применено к рабочей БД: 0
- Осталось обработать: 28
- Заблокировано: 28

## Применение

Репозиторная база не изменяется: используется вариант B. Скрипт читает `.env`,
`DATABASE_URL` и `MEDIA_ROOT`; не переключает БД автоматически. Для базы этого
репозитория в вашей конфигурации должен быть `DATABASE_URL=sqlite:///./elixir-fictional.db`.
Стандартная `elixir.db` содержит старый каталог и старую схему — скрипт откажется её изменять.

```bash
git pull
uv run python -m scripts.upgrade_images --dry-run
uv run python -m scripts.upgrade_images
```

Один товар: добавьте `--slug <slug>`. Повторный запуск сохраняет ручные фотографии,
проверяет идентичность товара и не создаёт дубликаты медиа. Не запускает seed и миграции.
Сначала проверьте dry-run. Дополнительные фотографии и общий MediaAsset не изменяются.
READY означает опубликованный файл с манифестом, APPLIED — применение к рабочей БД.
Наличие фото только в тестовой копии базы не считается APPLIED.

## Товары

| Товар | Slug | Статус | Файл | Источник |
|---|---|---|---|---|
| Dior Sauvage EDT | `dior-sauvage-edt` | EXISTING | `data/media/products/05c46423cf634acc9f064cf20a85bf8b.webp` | Существующая медиатека; происхождение не переатрибутировано |
| Dior Fahrenheit EDT | `dior-fahrenheit-edt` | READY | `data/catalog/images/dior-fahrenheit-edt.webp` | [PNGimg](https://pngimg.com/image/10287) |
| Dior J'adore EDP | `dior-jadore-edp` | READY | `data/catalog/images/dior-jadore-edp.webp` | [Dior](https://www.dior.com/en_us/beauty/products/j%E2%80%99adore-eau-de-parfum-Y0998031.html); лицензия на повторную публикацию не проверена. |
| Dior Miss Dior EDP | `dior-miss-dior-edp` | READY | `data/catalog/images/dior-miss-dior-edp.webp` | [idealo](https://www.idealo.fr/prix/201542854/dior-miss-dior-2021-eau-de-parfum-100-ml.html); лицензия на повторную публикацию не проверена. |
| Chanel Bleu de Chanel EDP | `chanel-bleu-de-chanel-edp` | READY | `data/catalog/images/chanel-bleu-de-chanel-edp.webp` | [PNGimg](https://pngimg.com/image/10301) |
| Chanel Coco Mademoiselle EDP | `chanel-coco-mademoiselle-edp` | READY | `data/catalog/images/chanel-coco-mademoiselle-edp.webp` | [Vivantis](https://www.vivantis.ro/parfumuri/chanel-coco-mademoiselle-edp.html); лицензия на повторную публикацию не проверена. |
| Chanel Chance Eau Tendre EDT | `chanel-chance-eau-tendre-edt` | READY | `data/catalog/images/chanel-chance-eau-tendre-edt.webp` | [idealo](https://www.idealo.es/precios/3333546/chanel-chance-eau-tendre-eau-de-toilette.html); лицензия на повторную публикацию не проверена. |
| Chanel N°5 EDP | `chanel-no5-edp` | READY | `data/catalog/images/chanel-no5-edp.webp` | [PNGimg](https://pngimg.com/image/10260) |
| Yves Saint Laurent Y EDP | `yves-saint-laurent-y-edp` | READY | `data/catalog/images/yves-saint-laurent-y-edp.webp` | [Sephora India](https://sephora.in/product/yves-saint-laurent-y-eau-de-parfum-v-100ml); лицензия на повторную публикацию не проверена. |
| Yves Saint Laurent La Nuit de L'Homme EDT | `yves-saint-laurent-la-nuit-de-lhomme-edt` | READY | `data/catalog/images/yves-saint-laurent-la-nuit-de-lhomme-edt.webp` | [Lyko](https://lyko.com/en/yves-saint-laurent/yves-saint-laurent-lhomme-la-nuit-edt-100ml); лицензия на повторную публикацию не проверена. |
| Yves Saint Laurent Libre EDP | `yves-saint-laurent-libre-edp` | READY | `data/catalog/images/yves-saint-laurent-libre-edp.webp` | [Faces](https://www.faces.ae/en/p/ysl-libre-eau-de-parfum-eau-de-parfum-PM_YVES_SAINT_LAURENT_Libre_EDP.html); лицензия на повторную публикацию не проверена. |
| Yves Saint Laurent Black Opium EDP | `yves-saint-laurent-black-opium-edp` | READY | `data/catalog/images/yves-saint-laurent-black-opium-edp.webp` | [YSL Beauty](https://www.yslbeauty.at/dufte/dufte-fur-sie/black-opium/black-opium-eau-de-parfum/WW-40701YSL.html); лицензия на повторную публикацию не проверена. |
| Giorgio Armani Acqua di Giò EDT | `giorgio-armani-acqua-di-gio-edt` | READY | `data/catalog/images/giorgio-armani-acqua-di-gio-edt.webp` | [Javier Velez, Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Acqua_di_gio.jpg), [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/); адаптация под той же лицензией, изменения указаны в манифесте. |
| Giorgio Armani Stronger With You Intensely EDP | `giorgio-armani-stronger-with-you-intensely-edp` | READY | `data/catalog/images/giorgio-armani-stronger-with-you-intensely-edp.webp` | [Brocard](https://www.brocard.ua/ru/product/parfyumirovannaya-voda-giorgio-armani-stronger-with-you-intensely-100-ml-068434); лицензия на повторную публикацию не проверена. |
| Giorgio Armani Sì EDP | `giorgio-armani-si-edp` | READY | `data/catalog/images/giorgio-armani-si-edp.webp` | [Brocard](https://www.brocard.ua/ru/product/parfyumirovannaya-voda-giorgio-armani-si-100-ml-001749); лицензия на повторную публикацию не проверена. |
| Giorgio Armani My Way EDP | `giorgio-armani-my-way-edp` | READY | `data/catalog/images/giorgio-armani-my-way-edp.webp` | [Empik](https://www.empik.com/giorgio-armani-my-way-woda-perfumowana-90-ml-giorgio-armani%2Cp1250839844%2Cperfumy-p); лицензия на повторную публикацию не проверена. |
| Versace Eros EDT | `versace-eros-edt` | READY | `data/catalog/images/versace-eros-edt.webp` | [WOM Perfume](https://www.womperfume.com/products/eros-3-4-oz-edt-for-men); лицензия на повторную публикацию не проверена. |
| Versace Dylan Blue EDT | `versace-dylan-blue-edt` | READY | `data/catalog/images/versace-dylan-blue-edt.webp` | [Sensation Profumerie](https://www.sensationprofumerie.it/versace-pour-homme-dylan-blue-eau-de-toilette-P109914); лицензия на повторную публикацию не проверена. |
| Versace Bright Crystal EDT | `versace-bright-crystal-edt` | READY | `data/catalog/images/versace-bright-crystal-edt.webp` | [Notino](https://www.notino.de/versace/bright-crystal-eau-de-toilette-fur-damen/); лицензия на повторную публикацию не проверена. |
| Versace Crystal Noir EDT | `versace-crystal-noir-edt` | BLOCKED | — | Есть кандидат [TOPpng](https://toppng.com/free-image/versace-crystal-noir-eau-de-toilette-90-ml-versace-crystal-noir-3-oz-90-ml-eau-de-toilette-spray-PNG-free-PNG-Images_245695), заявленный как EDT 90 мл, но [условия TOPpng](https://toppng.com/page/terms-of-service) прямо указывают, что сайт не выдаёт лицензию. Разрешение автора не подтверждено. |
| Rabanne 1 Million EDT | `rabanne-1-million-edt` | READY | `data/catalog/images/rabanne-1-million-edt.webp` | [Jacek Halicki, Wikimedia Commons](https://commons.wikimedia.org/wiki/File:2023_Woda_toaletowa_Paco_Rabanne_1_Million.jpg), [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/); адаптация под той же лицензией. |
| Rabanne Invictus EDT | `rabanne-invictus-edt` | BLOCKED | — | [Rabanne](https://www.rabanne.com/ww/en/fragrance/p/invictus--000000000065249520) подтверждает оригинальный EDT в серебристом флаконе-кубке. [Кандидат PNGEgg](https://www.pngegg.com/en/png-eqypw) смешивает EDT и Intense в описании; не подтверждены вариант и право на перепубликацию исходного снимка. |
| Rabanne Lady Million EDP | `rabanne-lady-million-edp` | BLOCKED | — | [Оригинал Rabanne](https://www.rabanne.com/ww/en/fragrance/p/lady-million--000000000065051774_BASE) подтверждает EDP. Лицензированный на странице [PNGimg №10252](https://pngimg.com/image/10252) показывает другой выпуск, Lady Million Absolutely Gold. Для подходящего оригинального packshot право на повторную публикацию не подтверждено. |
| Rabanne Fame EDP | `rabanne-fame-edp` | BLOCKED | — | [Фотографии Rabanne](https://www.rabanne.com/us/en_US/fragrance/p/fame--000000000065170086) подтверждают исходный Fame EDP, не Parfum или Intense, но разрешение на повторную публикацию не подтверждено. В открытых фотокаталогах не найден проверенный снимок точного выпуска с подходящей лицензией. |
| Jean Paul Gaultier Le Male Le Parfum EDP Intense | `jean-paul-gaultier-le-male-le-parfum` | BLOCKED | — | [Официальная карточка 125 мл](https://www.jeanpaulgaultier.com/ww/en/p/range-le-male/le-male-le-parfum-eau-de-parfum-intense-000000000065156533) подтверждает чёрный полосатый Le Parfum EDP Intense, не Elixir. Право на публикацию официального кадра не подтверждено; точное независимое фото с подходящей лицензией не найдено. |
| Jean Paul Gaultier Ultra Male EDT Intense | `jean-paul-gaultier-ultra-male` | BLOCKED | — | [Jean Paul Gaultier](https://www.jeanpaulgaultier.com/us/en_US/p/range-le-male/ultra-male-eau-de-toilette-intense-000000000065127311) подтверждает EDT Intense и тёмно-синий торс с чёрными полосами. Права на официальный packshot не подтверждены, а поиск источников с открытой лицензией не дал проверенного фото точного варианта. |
| Jean Paul Gaultier La Belle EDP | `jean-paul-gaultier-la-belle-edp` | BLOCKED | — | [Jean Paul Gaultier](https://www.jeanpaulgaultier.com/ww/en/p/range-la-belle/la-belle-eau-de-parfum-000000000065132209) подтверждает оригинальный EDP с цветочным ожерельем, не Le Parfum. Разрешение на публикацию официального фото не подтверждено; независимое фото с проверенной лицензией не найдено. |
| Jean Paul Gaultier Scandal EDP | `jean-paul-gaultier-scandal-edp` | BLOCKED | — | [Jean Paul Gaultier](https://www.jeanpaulgaultier.com/ww/en/p/range-scandal/scandal-eau-de-parfum-000000000065176518) подтверждает оригинальный женский Scandal EDP, не Pour Homme или Le Parfum. Разрешение на перепубликацию packshot не найдено; независимый кандидат с проверенной лицензией не подтверждён. |
| Carolina Herrera Bad Boy EDT | `carolina-herrera-bad-boy-edt` | BLOCKED | — | У [официального пресс-кита](https://badboy-press.carolinaherrera.com/) есть оригинальные packshot EDT для прессы, но на проверенной странице не указано разрешение перерабатывать и публиковать их в открытом товарном репозитории. Независимый снимок с подходящей лицензией не подтверждён. |
| Carolina Herrera 212 VIP Men EDT | `carolina-herrera-212-vip-men-edt` | BLOCKED | — | [Carolina Herrera](https://www.carolinaherrera.com/us/en/p-fragrance/212-vip-men?sku=000000000065116790) подтверждает серебристый флакон исходного EDT, не Black или Rosé. Право на публикацию официального изображения не подтверждено; альтернативный снимок с подходящей лицензией не найден. |
| Carolina Herrera Good Girl EDP | `carolina-herrera-good-girl-edp` | BLOCKED | — | [Carolina Herrera](https://www.carolinaherrera.com/ww/en/editorial/fragrances-good-girl) подтверждает исходный тёмно-синий Good Girl EDP. У [PNGWing](https://www.pngwing.com/en/free-png-xlrds) есть кандидат с пометкой Non-commercial use, но страница смешивает EDT/EDP и не подтверждает автора или разрешение правообладателя на перепубликацию. |
| Carolina Herrera Very Good Girl EDP | `carolina-herrera-very-good-girl-edp` | BLOCKED | — | [Carolina Herrera](https://www.carolinaherrera.com/ww/en/p-fragrance/very-good-girl) подтверждает красный флакон Very Good Girl EDP. Для фото производителя разрешение на повторную публикацию не подтверждено; подходящий открыто лицензированный снимок исходной версии не найден. |
| Tom Ford Oud Wood EDP | `tom-ford-oud-wood-edp` | BLOCKED | — | [Tom Ford Beauty](https://www.tomfordbeauty.com/products/oud-wood-eau-de-parfum) подтверждает Oud Wood EDP. [PNGWing](https://www.pngwing.com/en/free-png-kskor) не подтверждает права автора и смешивает обозначения EDP/EDT; CGI-изображение из портфолио не является фотографией. Право на публикацию официального кадра не подтверждено. |
| Tom Ford Tobacco Vanille EDP | `tom-ford-tobacco-vanille-edp` | BLOCKED | — | [Tom Ford Beauty](https://www.tomfordbeauty.com/products/tobacco-vanille-eau-de-parfum) показывает исходный EDP отдельно от Parfum. Разрешение на перепубликацию официального packshot не подтверждено; проверенного независимого снимка под подходящей лицензией не найдено. |
| Tom Ford Lost Cherry EDP | `tom-ford-lost-cherry-edp` | BLOCKED | — | [Tom Ford Beauty](https://www.tomfordbeauty.com/products/lost-cherry-eau-de-parfum) подтверждает оригинальный Lost Cherry EDP. Для официального снимка разрешение на перепубликацию не найдено; открыто лицензированное независимое фото с подтверждённым точным вариантом не найдено. |
| Tom Ford Ombré Leather EDP | `tom-ford-ombre-leather-edp` | BLOCKED | — | [Tom Ford Beauty](https://www.tomfordbeauty.com/product/ombre-leather-eau-de-parfum?size=50_ml) подтверждает нужный EDP, не Parfum. Для официального кадра нет подтверждения разрешения на перепубликацию; в открытых каталогах не найден проверенный независимый снимок. |
| Maison Margiela Replica By the Fireplace EDT | `maison-margiela-by-the-fireplace-edt` | BLOCKED | — | [Maison Margiela](https://www.maisonmargiela-fragrances.us/fragrances/replica-eau-de-toilette/replica-by-the-fireplace/MM005.html?geo=false) подтверждает EDT. У найденных CC BY YouTube-обзоров нет отдельно подтверждённого оригинального товарного снимка; материалы Maison Margiela и L’Oréal не подтверждают разрешение на перепубликацию фото. |
| Maison Margiela Replica Jazz Club EDT | `maison-margiela-jazz-club-edt` | BLOCKED | — | [Maison Margiela](https://www.maisonmargiela-fragrances.us/fragrances/replica/replica-jazz-club/MM008.html) подтверждает стандартный флакон Jazz Club EDT с хлопковой этикеткой. Не заменён другим оформлением Limited Edition. Для точного снимка право на публикацию не подтверждено. |
| Maison Margiela Replica Lazy Sunday Morning EDT | `maison-margiela-lazy-sunday-morning-edt` | BLOCKED | — | [Maison Margiela](https://www.maisonmargiela-fragrances.us/fragrances/replica-eau-de-toilette/replica-lazy-sunday-morning/MM009.html) подтверждает базовый EDT, не лимитированный флакон с узором Sandstorm. Подтверждённое разрешение на перепубликацию packshot или подходящего независимого фото не найдено. |
| Maison Margiela Replica Beach Walk EDT | `maison-margiela-beach-walk-edt` | BLOCKED | — | [Maison Margiela](https://www.maisonmargiela-fragrances.us/fragrances/replica-eau-de-toilette/replica-beach-walk/MM003.html) подтверждает Beach Walk EDT и отличает флакон от рефила. Разрешение на публикацию официального снимка не подтверждено, подходящее точное фото с открытой лицензией не найдено. |
| Jo Malone London Wood Sage & Sea Salt Cologne | `jo-malone-london-wood-sage-sea-salt-cologne` | BLOCKED | — | [Jo Malone London](https://www.jomalone.com/scents/woody/wood-sage-sea-salt) подтверждает Cologne 100 мл, не спрей для тела или диффузор. Разрешение на повторную публикацию брендового фото и подходящая независимая альтернатива не подтверждены. |
| Jo Malone London English Pear & Freesia Cologne | `jo-malone-london-english-pear-freesia-cologne` | BLOCKED | — | [Jo Malone London](https://www.jomalone.com/product/25946/12553/colognes/english-pear-freesia-cologne) подтверждает Cologne English Pear & Freesia, не English Pear & Sweet Pea. Разрешение на публикацию официального изображения не найдено; точная независимая фотография с подтверждённой лицензией не найдена. |
| Jo Malone London Peony & Blush Suede Cologne | `jo-malone-london-peony-blush-suede-cologne` | BLOCKED | — | [Jo Malone London](https://www.jomalone.com/product/25946/27028/colognes/peony-blush-suede-cologne/) подтверждает стандартный Cologne, не декоративное лимитированное оформление. Для оригинального изображения право на перепубликацию не подтверждено; открыто лицензированное точное фото не найдено. |
| Jo Malone London Lime Basil & Mandarin Cologne | `jo-malone-london-lime-basil-mandarin-cologne` | BLOCKED | — | [Jo Malone London](https://www.jomalone.com/product/25946/10101/colognes/lime-basil-mandarin-cologne) подтверждает Cologne отдельно от Room Spray, которым нельзя его подменять. Подходящая фотография с подтверждённым разрешением на переработку и публикацию не найдена. |
| Maison Francis Kurkdjian Baccarat Rouge 540 EDP | `maison-francis-kurkdjian-baccarat-rouge-540-edp` | BLOCKED | — | [Maison Francis Kurkdjian](https://www.franciskurkdjian.com/us-en/p/baccarat-rouge-540-eau-de-parfum-RA12232.html) подтверждает прозрачный флакон EDP, не красный Extrait. Есть фотография в пресс-релизе, но подтверждённого права перерабатывать и публиковать её в открытой витрине нет; точный независимый кандидат не подтверждён. |
| Maison Francis Kurkdjian Grand Soir EDP | `maison-francis-kurkdjian-grand-soir-edp` | BLOCKED | — | [Maison Francis Kurkdjian](https://www.franciskurkdjian.com/us-en/p/grand-soir-eau-de-parfum-RA122581.html) подтверждает Grand Soir EDP, не соседний аромат Petit Matin. Отдельного разрешения на официальное фото не найдено; подходящий открыто лицензированный снимок не подтверждён. |
| Maison Francis Kurkdjian Gentle Fluidity Gold EDP | `maison-francis-kurkdjian-gentle-fluidity-gold-edp` | BLOCKED | — | [Maison Francis Kurkdjian](https://www.franciskurkdjian.com/us-en/p/gentle-fluidity-gold-edition---eau-de-parfum-10228021.html) подтверждает именно Gold Edition EDP, не Silver и не Hair Perfume. Не найден снимок точной версии с подтверждёнными правами на повторную публикацию. |
| Maison Francis Kurkdjian Aqua Universalis EDT | `maison-francis-kurkdjian-aqua-universalis-edt` | BLOCKED | — | [Maison Francis Kurkdjian](https://www.franciskurkdjian.com/us-en/p/aqua-universalis-eau-de-toilette-RA130321.html) подтверждает исходный Aqua Universalis EDT, не Forte. Для оригинального снимка разрешение на повторную публикацию не подтверждено; независимое лицензированное фото точного выпуска не найдено. |
| Lattafa Asad EDP | `lattafa-asad-edp` | EXISTING | `data/media/products/b215c6bd9b6d4ffc8ea84e7dee711813.webp` | Существующая медиатека; происхождение не переатрибутировано |
| Lattafa Yara EDP | `lattafa-yara-edp` | EXISTING | `data/media/products/e34dc96dedf145bf8f5513fab91e6496.webp` | Существующая медиатека; происхождение не переатрибутировано |
| Lattafa Khamrah EDP | `lattafa-khamrah-edp` | EXISTING | `data/media/products/bf94c0f0e3604529adbee06275f21120.webp` | Существующая медиатека; происхождение не переатрибутировано |
| Lattafa Bade'e Al Oud Oud for Glory EDP | `lattafa-badee-al-oud-oud-for-glory-edp` | EXISTING | `data/media/products/95208c81d6ab49ae87c9a5f3ba7f6f19.webp` | Существующая медиатека; происхождение не переатрибутировано |

Проверенные исходники и статус разрешения указаны в манифесте. Строки BLOCKED ещё используют заглушки.
