# Прогресс замены фотографий товаров

Исходная проверка: `50906d7`, база `elixir-fictional.db`, 52 товара / 13 брендов.
Пять существующих фотографий визуально проверены и сохранены. Общая заглушка: MediaAsset 3,
`Без названия326_20261208225424.png`; исходная SHA-256:
`46b6e4ac81203ce7a08b2118d30fa20cc9f5f1523518d82ef521db7705d482e4`.
Подробные ID, объёмы, связи, имена и контрольные суммы: [image_inventory.json](../data/catalog/image_inventory.json).

## Сводка

- Всего товаров: 52
- Существующие фотографии: 5 товаров
- Новые опубликованные фотографии: 5
- Применено к рабочей БД: 0
- Осталось обработать: 42
- Заблокировано: 34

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
| Dior J'adore EDP | `dior-jadore-edp` | BLOCKED | — | PNGimg: только 251×380; NicePNG: HTTP 403; Klipartz: скачивается превью с шахматным фоном, концентрация визуально не подтверждена. Подходящий оригинал с разрешённым использованием не получен — [проверенный кандидат](https://www.klipartz.com/en/sticker-png-xylia) |
| Dior Miss Dior EDP | `dior-miss-dior-edp` | BLOCKED | — | В каталоге явно указана версия 2021; найденный PNGimg показывает старую версию с металлическим бантом. Не подменяется другим выпуском. Для подходящего официального снимка разрешение на повторную публикацию пока не подтверждено — [отклонённое фото](https://pngimg.com/image/10242) |
| Chanel Bleu de Chanel EDP | `chanel-bleu-de-chanel-edp` | READY | `data/catalog/images/chanel-bleu-de-chanel-edp.webp` | [PNGimg](https://pngimg.com/image/10301) |
| Chanel Coco Mademoiselle EDP | `chanel-coco-mademoiselle-edp` | BLOCKED | — | Wikimedia CC BY 3.0: цветной фон и стеклянная подставка, концентрация на этикетке не подтверждена. PNGWing: оригинальная загрузка требует CAPTCHA. KindPNG: Personal Use Only не подтверждает право публичной публикации в каталоге. — [Wikimedia](https://commons.wikimedia.org/wiki/File:Coco_mademoiselle.jpg); [PNGWing](https://www.pngwing.com/en/free-png-sngkj) |
| Chanel Chance Eau Tendre EDT | `chanel-chance-eau-tendre-edt` | BLOCKED | — | Проверенный PNGimg 99991 оказался посторонним флаконом без маркировки Chanel. PngBuddy описывает рекламную композицию с женщиной и цветами; NicePNG предлагает 500×500 с Personal Use. Подходящий одиночный packshot с подтверждённым разрешением пока не получен. — [PngBuddy](https://pngbuddy.com/pngs/chanel-chance-eau-tendre-perfume-png-free-download); [NicePNG](https://www.nicepng.com/ourpic/u2q8i1w7w7i1o0w7_chanel-chance-eau-tendre-tester/) |
| Chanel N°5 EDP | `chanel-no5-edp` | READY | `data/catalog/images/chanel-no5-edp.webp` | [PNGimg](https://pngimg.com/image/10260) |
| Yves Saint Laurent Y EDP | `yves-saint-laurent-y-edp` | BLOCKED | — | Официальная карточка точно подтверждает Y EDP, но разрешение на повторную публикацию packshot не подтверждено. Поиск лицензированных альтернатив не дал подходящего файла: выдача PNG-каталогов содержит другие ароматы YSL или малые изображения. — [YSL Beauty](https://www.yslbeauty.com/int/fragrance/fragrance-for-him/y/y--eau-de-parfum/WW-50194YSL.html) |
| Yves Saint Laurent La Nuit de L'Homme EDT | `yves-saint-laurent-la-nuit-de-lhomme-edt` | BLOCKED | — | Найден кандидат PNGkit 800×800, обозначенный EDT, но запрос самого PNG возвращает HTTP 403; файл и соответствие визуально не подтверждены. Официальный packshot не имеет подтверждённого разрешения на повторную публикацию. — [PNGkit](https://www.pngkit.com/bigpic/u2r5u2e6e6y3y3q8/) |
| Yves Saint Laurent Libre EDP | `yves-saint-laurent-libre-edp` | BLOCKED | — | PNGitem ограничен Personal Use Only. PNGaaa указывает Non-commercial Use, но не называет автора/разрешение владельца и сохраняет права за владельцами в Terms; подтверждение для публичного репозитория отсутствует. PngBuddy описывает округлый гранёный флакон с золотой крышкой, что не соответствует Libre EDP. — [PNGaaa](https://www.pngaaa.com/detail/892503); [условия](https://www.pngaaa.com/terms); [PngBuddy](https://pngbuddy.com/pngs/yves-saint-laurent-libre-perfume-bottle-png-free-download) |
| Yves Saint Laurent Black Opium EDP | `yves-saint-laurent-black-opium-edp` | BLOCKED | — | [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Black_opium.jpg): собственное фото автора под CC BY-SA 4.0, но флакон снят без крышки, внутри упаковки, а основание обрезано; концентрация на снимке не подтверждена. Для подходящего [официального packshot](https://www.yslbeautyus.com/fragrance/womens-fragrances/black-opium/black-opium-eau-de-parfum/252YSL.html) разрешение на публикацию не подтверждено. |
| Giorgio Armani Acqua di Giò EDT | `giorgio-armani-acqua-di-gio-edt` | READY | `data/catalog/images/giorgio-armani-acqua-di-gio-edt.webp` | [Javier Velez, Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Acqua_di_gio.jpg), [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/); адаптация под той же лицензией, изменения указаны в манифесте. |
| Giorgio Armani Stronger With You Intensely EDP | `giorgio-armani-stronger-with-you-intensely-edp` | BLOCKED | — | [Armani Beauty](https://www.giorgioarmanibeauty-usa.com/fragrances/stronger-with-you-intensely-eau-de-parfum/ww-00180-arm.html) подтверждает нужный Intensely EDP. Для официального снимка и изображения в каталоге продавца не найдено разрешение на повторную публикацию; поиск по Wikimedia, Flickr и PNG-каталогам не дал проверенного кандидата с подходящими правами. |
| Giorgio Armani Sì EDP | `giorgio-armani-si-edp` | BLOCKED | — | [Линейка Armani Beauty](https://www.giorgioarmanibeauty-usa.com/fragrances/womens-perfume/si/) позволяет отличить оригинальный Sì от Passione и Intense. Для официального фото нет подтверждённого разрешения на публикацию; [страница PNGHUT](https://pnghut.com/png/AiYmGyhJxW/giorgio-armani-si-eau-de-parfum-spray-5-oz-by-perfume-toilette-transparent-png) недоступна для проверки файла и лицензии. |
| Giorgio Armani My Way EDP | `giorgio-armani-my-way-edp` | BLOCKED | — | [Каталог Armani](https://www.armani.com/en-us/giorgio-armani/fragrances/giorgio-armani/my-way/) отличает оригинальный EDP от Nectar, Intense и Ylang. Найденные фото в материалах бренда и рекламе не сопровождаются разрешением на перепубликацию; подходящий открыто лицензированный оригинал не подтверждён. |
| Versace Eros EDT | `versace-eros-edt` | BLOCKED | — | [Versace](https://www.versace.com/kz/en/men/accessories/fragrances-body-care/eros/eros-edt-100-ml/R740010-R100MLS_RNUL.html) и каталог Euroitalia подтверждают голубой флакон Eros Pour Homme EDT. Разрешение на повторную публикацию этих фото не подтверждено; точного альтернативного фото с проверенной лицензией не найдено. |
| Versace Dylan Blue EDT | `versace-dylan-blue-edt` | BLOCKED | — | [Versace](https://www.versace.com/kz/en/men/accessories/fragrances-body-care/dylan-blue-pour-homme/SET_Fragrances_DylanBluePourHomme.html) подтверждает Pour Homme EDT. Для официального packshot не найдено разрешение на перепубликацию, а [PNGitem](https://www.pngitem.com/middle/xhxibR_perfume-product-parfum-homme-versace-dylan-blue-hd/) указывает Personal Use Only. |
| Versace Bright Crystal EDT | `versace-bright-crystal-edt` | BLOCKED | — | [Versace](https://www.versace.com/us/en/women/accessories/fragrances-body-care/bright-crystal/SET_Fragrances_BrightCrystal.html) подтверждает Bright Crystal EDT, не Absolu. Подходящий [кандидат FavPNG](https://favpng.com/png_view/perfume-versace-bright-crystal-perfume-for-women-90ml-versace-bright-crystal-eau-de-toilette-spray-png/G7t7RLMR) помечен Editorial Use; разрешение на публикацию и обработку для витрины не подтверждено. |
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
| Jo Malone London Wood Sage & Sea Salt Cologne | `jo-malone-london-wood-sage-sea-salt-cologne` | PENDING | — | — |
| Jo Malone London English Pear & Freesia Cologne | `jo-malone-london-english-pear-freesia-cologne` | PENDING | — | — |
| Jo Malone London Peony & Blush Suede Cologne | `jo-malone-london-peony-blush-suede-cologne` | PENDING | — | — |
| Jo Malone London Lime Basil & Mandarin Cologne | `jo-malone-london-lime-basil-mandarin-cologne` | PENDING | — | — |
| Maison Francis Kurkdjian Baccarat Rouge 540 EDP | `maison-francis-kurkdjian-baccarat-rouge-540-edp` | PENDING | — | — |
| Maison Francis Kurkdjian Grand Soir EDP | `maison-francis-kurkdjian-grand-soir-edp` | PENDING | — | — |
| Maison Francis Kurkdjian Gentle Fluidity Gold EDP | `maison-francis-kurkdjian-gentle-fluidity-gold-edp` | PENDING | — | — |
| Maison Francis Kurkdjian Aqua Universalis EDT | `maison-francis-kurkdjian-aqua-universalis-edt` | PENDING | — | — |
| Lattafa Asad EDP | `lattafa-asad-edp` | EXISTING | `data/media/products/b215c6bd9b6d4ffc8ea84e7dee711813.webp` | Существующая медиатека; происхождение не переатрибутировано |
| Lattafa Yara EDP | `lattafa-yara-edp` | EXISTING | `data/media/products/e34dc96dedf145bf8f5513fab91e6496.webp` | Существующая медиатека; происхождение не переатрибутировано |
| Lattafa Khamrah EDP | `lattafa-khamrah-edp` | EXISTING | `data/media/products/bf94c0f0e3604529adbee06275f21120.webp` | Существующая медиатека; происхождение не переатрибутировано |
| Lattafa Bade'e Al Oud Oud for Glory EDP | `lattafa-badee-al-oud-oud-for-glory-edp` | EXISTING | `data/media/products/95208c81d6ab49ae87c9a5f3ba7f6f19.webp` | Существующая медиатека; происхождение не переатрибутировано |

Следующий товар: `jo-malone-london-wood-sage-sea-salt-cologne`.
