# Игры: карта GO Ultra и образ

`scripts/games-image.py` раскладывает игры манифеста `games/games.manifest` по
каталогам `/games`: на карту игр или в полный образ.

## Карта игр (GO Ultra)

У GO Ultra игры лежат на SD-карте с разделом exFAT `GAMES` (README, «Игры: SD-карта
(exFAT)»). `--card` кладёт их на смонтированную карту: карта вставлена в ПК или
открыта приставкой по USB-C (bare_app, «USB-диск»):

```sh
scripts/games-image.py --card /media/$USER/GAMES --board root@192.168.7.2   # все игры
scripts/games-image.py --card /media/$USER/GAMES --reuse --games pirates    # одна заново
scripts/games-image.py --card /media/$USER/GAMES --keep-work                # собранные игры оставить в <work>
```

Игры идут по одной: игра собирается в `<work>/games` (`work` манифеста), `rsync -rt`
переносит на карту то, что изменилось по размеру или времени, и игра удаляется из
`<work>`, так что на диске ПК нет второй копии всех игр. `--keep-work` оставляет их в
`<work>`; тогда следующий запуск с `--reuse` берёт игры оттуда и не собирает заново. Каталоги
на карте, которых нет в манифесте, не трогаются. Лишние файлы в каталоге игры
остаются; `--delete` их удаляет, в том числе положенные туда руками. Перед
копированием скрипт сверяет, хватит ли места.

Файлы строк `data` (шрифты Daemonica в префиксе Wine) нужны на `/data` приставки. `--card`
кладёт их исходники и на карту, в `redist/`: файл из `lab/redist` — по тому же пути
(`lab/redist/Fonts/arial.ttf` → `redist/Fonts/arial.ttf`), другой — в
`redist/<папка игры>/`. Копируется только то, чего нет или что отличается; из `redist/`
ничего не удаляется (`--delete` касается только каталогов игр). Приставка при каждом старте
(`card-recipes` из `S89recipes`, до bare_app) смотрит список `/usr/share/game-recipes/card/data.list`
(собран при сборке прошивки, `scripts/cardrecipes.py`): если папка игры есть на карте, а её
файла на `/data` нет, `game-install data` копирует его из `/games/redist` (или
`/usr/share/game-redist`), существующие файлы не трогает. Когда всё на месте, Python не
запускается. `--board ХОСТ` дополнительно копирует их на `/data` сразу по SSH (`tar` от root,
перезаписывая).

## Полный образ (GO Advance)

Без `--card` получается образ для прошивки, у которой раздел игр стоит на её же диске
(`IMAGE_DATA_SIZE_MB`, у GO Advance — SD-карта). Скрипт берёт образы прошивки
(`make FW=<fw> image`) и дописывает в них разделы данных, которые иначе создаёт при
первой загрузке `/etc/init.d/S05data`:

| Раздел | Где | Что |
|---|---|---|
| p3 ext4 `data` | `/data` | файлы строк `data` манифеста (шрифты в префиксе Wine и т. п.); потом сохранения и настройки |
| p4 FAT32 `GAMES` | `/games` | каталог на каждую игру манифеста, размер — игры плюс `games_free_mb` |

Разделы стоят там, где их ищет S05data (`IMAGE_DATA_START_MB`, `IMAGE_DATA_SIZE_MB`
из `configs/<fw>_defconfig`), поэтому первая загрузка находит их и оставляет как есть.
Root и loop-устройства не нужны: ext4 собирается `mke2fs -d` под `fakeroot`, FAT32 —
`mkfs.vfat` и `mcopy` (mtools), обложки — Python PIL. Манифест для такого образа
указывает в `[image]` свою прошивку (`fw`) и её образы (`base`, `base_emmc`).

```sh
scripts/games-image.py -m МАНИФЕСТ                       # оба образа
scripts/games-image.py -m МАНИФЕСТ --only sd             # один
scripts/games-image.py -m МАНИФЕСТ --reuse --games doom  # остальные игры из прошлого раза
```

Результат — `<out>/<name>.img` (и `<name>-emmc.img`). Файлы разреженные: раздел
данных пустой. Запись — штатными целями с другим файлом:
`make FW=<fw> flash IMAGE_FILE=<образ> DEV=/dev/sdX`. Запись образа стирает всё, что
было на `/data` и `/games` платы, включая сохранения. Раздел игр в образе не
растягивается до конца карты: если нужно место под игры, копируемые потом, задайте
`games_free_mb` или `games_size_mb`.

## Карта GO Advance

`games/oga.manifest` — игры GO Ultra, которые тянет GO Advance (RTCW, Fallout 1 и 2,
«Как достать соседа» 1 и 2, Serious Sam 1 и 2, Syberia), с теми же источниками и своими
настройками из `games/<игра>/overlay-oga` (экран 480×320, один стик; Fallout —
`FALLOUT_SCREEN` и `FALLOUT_BAR` для `fallout/prepare.sh`; Serious Sam —
`SSAM_LAYOUT=oga` для `serioussam/controls.py`: стик смотрит, крестовина ходит, ~27–30 fps;
Syberia — с `wine.ini` GO Ultra: стик — курсор, вступительный ролик на OGA чёрный —
F1 пропускает). Раздел `GAMES` у OGA — p4 его единственной
SD-карты, поэтому `--card` указывает на сам `<work>/games`, а на плату игры идут по
ssh (`tar`, `/games` перемонтируется на запись). Подробности и что не перенесено —
[docs/boards/oga.md](../docs/boards/oga.md), «Игры с GO Ultra».

## Данные проекта вне git: `lab/`

Всё, что не входит в git и не нужно самой сборке (Buildroot живёт на ext4 в
`output/`), лежит в одном месте — `/media/D/OdroidLab`, а в корне SDK на него
указывает ссылка `lab` (в `.gitignore`; на новом ПК:
`ln -s /media/D/OdroidLab lab`):

| Каталог | Что |
|---|---|
| `lab/games/` | игры манифеста (кроме Steam: они остаются в библиотеке Steam, `steam` в `[image]`) |
| `lab/redist/` | DLL (`SysWOW64/`) и шрифты (`Fonts/`) из Windows, которые манифест кладёт к играм |
| `lab/images/` | собранные образы с играми (`out`, `work` манифеста) |
| `lab/backups/<плата>/` | снятые с плат бэкапы: eMMC, загрузочная область, FIP, /data, карта игр |
| `lab/wip/` | исходники и сборки на время работы (box64, innoextract, RTCW, sdk-dl…) |

Пути в манифесте — относительно SDK (`lab/games/...`) или через `${steam}`, без
`/media/...` разделов Windows.

## Манифест

`games.manifest` — ini-файл. В `[image]`: прошивка (`fw`), промежуточные файлы
(`work`, нужно место на размер игр), для образа — образы прошивки (`base`,
`base_emmc`), куда класть результат (`out`, `name`) и запас места на `/games`. Дальше по секции на игру:

| Ключ | Что |
|---|---|
| `dir` | каталог на `/games` (по умолчанию имя секции) |
| `install` | `copy` — `source` целиком без `exclude`; `homm3`, `halflife` — `scripts/<x>-install.sh` (только нужное движку, `options` — его ключи); `none` — только файлы ниже |
| `source` | игра на этом компьютере |
| `exclude` | шаблон того, что не копировать (путь от `source` или имя), можно несколько строк |
| `file` | `SRC [-> DST]`: ещё файл в каталог игры, можно несколько |
| `overlay` | каталог SDK, который кладётся поверх игры (`wine.ini`, настройки) |
| `run` | программа после копирования, с `GAME_DIR`, `SOURCE`, `SDK_DIR`, `DATA_DIR` |
| `data` | `SRC -> DST`: файлы на `/data` (путь от `/data`), можно несколько |
| `cover` | картинка для главного экрана bare_app: файл, `АРХИВ:ЗАПИСЬ` из `.lod`/`.wad` игры, `ПРОГРАММА.exe:icon` (её самый большой значок) или `ВИДЕО.bik:СЕКУНДЫ` (кадр ролика, ffmpeg); обрезается в квадрат (`cover_crop`: `center`, `top`, `bottom`, `left`, `right`, `fit`), 240×240, `cover.png` в каталоге игры |
| `cover_back` | картинка-фон для значка: размывается и затемняется, `cover` кладётся на неё целиком с тенью |
| `cover_alt`, `cover_alt_crop` | картинка самой игры (`game:ПУТЬ`) для приставки, когда `cover` — файл только ПК (Steam, `lab/`) |
| `detect` | `ПУТЬ \| ПУТЬ ...`: файлы игры от её каталога, все должны быть; по ним приставка узнаёт игру в папке `install` (без учёта регистра). Без `detect` и `gog` игра на приставке не ставится |
| `gog` | номер игры в GOG (`goggame-<номер>.info` в её каталоге), можно несколько через пробел; проверяется раньше `detect` |
| `title` | название на экране установки, если у игры нет своего `wine.ini` или `game.ini` (VCMI, Xash3D) |
| `language` | язык распаковки установщика (`innoextract --language`), когда в обычном наборе нет всех файлов игры |

Пути без `/` в начале — от корня SDK; в `file`, `data`, `cover` работают шаблоны.

## Установка на приставке (GO Ultra)

Тот же манифест ставит игры на самой приставке: экран bare_app «Установка игр» (кнопка
«+» на главном экране) запускает `/usr/bin/game-install` (`scripts/game-install`).
Секции манифеста выполняет общий модуль `scripts/gamerecipe.py`, его же использует
`games-image.py`, поэтому игра встаёт одинаково с компьютера и на приставке. В rootfs
(`board/ogu/buildroot/post-build.sh`) лежат `/usr/share/game-recipes`: `games/` целиком,
`gamerecipe.py`, `game_pictures.py` и `wine.ini` Pirates!. Для них в прошивке есть
Python 3 и Pillow (обложки, `prepare.sh`) и пакеты SDK
(`board/common/buildroot/package/`):

| Пакет | Зачем |
|---|---|
| `innoextract` (ветка master: Inno Setup до 6.4) | распаковка установщиков GOG (`setup_*.exe` и `.bin`) |
| `cabextract` | DLL DirectX из `.cab`: из `__redist` установщиков GOG и пакета Microsoft `directx_Jun2010_redist.exe` |
| `openal-soft-win32` | `soft_oal.dll` в `/usr/share/game-redist`: The Book of Unwritten Tales не просит его у игрока |
| `game-frame` | кадр ролика для обложки (`cover = ВИДЕО.bik:СЕКУНДЫ`): в прошивке ffmpeg без программы `ffmpeg` |

`poplaunch.exe` для Prince of Persia собирается в post-build: на приставке нет
llvm-mingw. Там же `scripts/user-guide.py` собирает руководство пользователя в один
HTML (`/usr/share/doc/user-guide.html`). `game-install prepare-card` (его вызывает
`usb-disk start`, до того как карта уйдёт компьютеру) создаёт на карте папки `install`
и `redist` с памятками и кладёт руководство в корень карты («Руководство.html»).

Порядок такой. Игрок кладёт в `/games/install` установщик GOG (сам по себе или в
папке) или каталог установленной игры.

- **Поиск.** `game-install scan` ищет в каждой записи игру: сначала по `gog`, затем по
  `detect`, до 4 уровней вглубь. У установщика ищет в его списке файлов
  (`innoextract --list-sizes`, `gamerecipe.find_in_listing`), не распаковывая.
  Секции с большим числом файлов в `detect` проверяются раньше. В `detect` ставят то,
  чего нет в похожих каталогах: у NFSU это `Tracks`, иначе за игру принималась её
  русская подпапка; у HotA (Wine) это `HotA.dat`, чтобы папка с HotA не ушла в VCMI.
- **Распаковка установщика.** `game-install install` распаковывает установщик в
  `install/.unpack-<имя>` (`innoextract --gog -m`, строки `progress N`). Язык:
  `language` секции, иначе русский, если с ним в списке остаются все файлы `detect`
  (GOG помечает все файлы Cold Fear как en-US, `--language ru-RU` выкинул бы игру),
  иначе все файлы. 32-битные `.cab` DirectX из `__redist` остаются в
  `/games/redist/DirectX` для следующих игр.
- **Установка.** Каталог игры переносится на место, а не копируется (тот же раздел
  exFAT, места не нужно). Затем добавляются `file`, `overlay`, обложка, `run` и
  `data`. Исключённое (`exclude`) удаляется после шага обложки: обложка Worms — его
  `language_setup.png`. После успеха удаляются распакованное и файлы установщика.
  Протокол вывода для bare_app описан в шапке `scripts/game-install`.

Чего на приставке нет:

- **Файлы с ПК** (`lab/redist/...`: DLL, шрифты; `${installers}/...` в `env`)
  берутся по имени (шаблону), без учёта регистра и на любой глубине: из
  `/games/redist`, `/usr/share/game-redist`, распакованного установщика, а также из
  `.cab` в них. DLL принимаются только 32-битные (машина PE 0x14c). `scan` заранее
  говорит, чего не хватает (`need`), экран показывает «нужны файлы». Чего нет нигде, то
  пропускается и называется (`skip file`). Руководство пользователя, глава «Установка
  игр», объясняет, где игроку взять каждый файл. Новой секции с такими файлами нужна
  строка в той таблице.
- **Пути под `source`** секции (`file`, `cover`, RTCW `pak0.pk3`) переносятся на
  найденный каталог. Обложка `game:ПУТЬ` берётся из установленной игры. Если `cover` —
  файл только ПК (картинка библиотеки Steam, коробка в `lab/`), на приставке берётся
  `cover_alt` (картинка самой игры), иначе значок программы.
- **Папки установщика** GOG (`__redist`, `commonappdata`, `tmp`) удаляются сразу
  после распаковки (DirectX уже отложен), отдельные `exclude` для них в рецептах не
  нужны. `__support` остаётся: то, что из него копирует скрипт установщика GOG, делает
  `run` рецепта (Cold Fear: `saves/COLDFEAR.DAT`).
- **`run`** получает `SOURCE` — где игра лежала до переноса: после переноса её там
  нет, но то, что лежало рядом (NFSU `rus/`), осталось. Скрипт `run` на приставке
  работает с `python3` и busybox (без `iconv`, numpy, ImageMagick, llvm-mingw); если
  он падает, игра остаётся поставленной (`skip prepare`).
- **`install = homm3`, `halflife`.** Bash-скрипты для ПК на приставке не работают (нет
  bash и curl). То же копирование делают `_copy_homm3` и `_copy_halflife` из
  `gamerecipe.py`. Моды VCMI (`HOMM3_MODS`) берутся из zip в папках redist. При
  переустановке остаются те, что были на карте. Каталог из `install` после
  копирования удаляется, как перенесённый. Название берётся из ключа `title`.
- `doom` (в образе) и `ut2004` на приставке не ставятся: у них нет `detect`.

Игра без секции ставится как Windows-игра. Игрок выбирает её программу (`--exe`; у игр
GOG первой стоит основная программа из `goggame-*.info`), `game-install` пишет
`wine.ini` (`name`, `exe`) и делает обложку из значка. Каталог на карте получает имя
по записи в `install`: латиница, кириллица транслитерируется, при совпадении
добавляется `-2`.

Проверка на ПК: `GAME_INSTALL_GAMES`, `GAME_INSTALL_DATA`, `GAME_INSTALL_RECIPES`
(копия рецептов, как в rootfs, без `lab/`) и `GAME_INSTALL_REDIST` подменяют каталоги
приставки, `GAME_INSTALL_LOCK` — файл-замок (на приставке `/run/game-install.lock`:
установку и удаление `game-install` делает по одной, вторая сразу `fail busy`; так
экран «+» и страница bare-web не мешают друг другу), `innoextract` и `cabextract` нужны в `PATH`. Игры кладите копией, а не
ссылкой на `lab/games` (2026-11-23 перенос через ссылку удалил файлы в `lab`). Теперь
`game-install` ставит только записи самой папки `install` и через символьную ссылку не
переносит (тогда копирует), `gamerecipe` отказывается переносить ссылку и ставить игру
из её же каталога.
Проверено 2026-11-23: Cold Fear из установщика (результат как на ПК, 417 файлов),
Worms с DLL из `.cab` (своих и пакета Microsoft), Heroes III (489 файлов) и Half-Life
(4251 файл) — побайтно как у скриптов ПК.

## Раскладка

У всех игр одна схема, отступления — только где у игры нет такого действия или её
меню требуют другого (Prince of Persia, Shade: меню щёлкаются мышью, поэтому A —
левый клик). F1 во всех играх открывает главное меню игры (в «Героях» — системные
опции), сворачивает игру F5.

Экшены и шутеры (DOOM 3, RTCW, Serious Sam, Half-Life, Doom, Shade, Knights of the
Temple, Prince of Persia, «Корсары»):

| Кнопка | Действие |
|---|---|
| левый / правый стик | ходьба / обзор, камера |
| R1 | огонь, удар |
| L1 | перезарядка, блок |
| A | действие (и выбор в меню) |
| B | прыжок (и назад в меню) |
| X | присесть |
| Y | особое: фонарик, бомба, рывок, перемотка |
| L2 / R2 | прошлое / следующее оружие |
| крестовина | своё у игры: ходьба, второй режим огня, оружие |
| F1 | меню, пропуск |
| F2 / F3 | быстрая загрузка / быстрое сохранение |
| F4 | карта, журнал, инвентарь (PDA, ИНЕРТАН) |

Игры с мышью (Monkey Island, Syberia, Daemonica, Neighbours, Fallout, Герои III / HotA,
Pirates!):

| Кнопка | Действие |
|---|---|
| левый стик | курсор |
| правый стик, крестовина | прокрутка карты, камера, ходьба |
| A | левый клик |
| B | назад (Esc) |
| Y | правый клик |
| X | главная клавиша игры: Enter, инвентарь, «да» |
| L1 | лупа (где есть) |
| F1 | меню (Esc; HotA — системные опции, O) |
| F2 / F3 | загрузка / сохранение |
| F4 | карта, журнал, персонаж, конец хода |

Гонки NFSU и NFS: Most Wanted и The Bard's Tale (свой геймпад XInput, игра рисует его
кнопки) — как задумано игрой (в обеих NFS тормоз на B, газ также на R1, тормоз на L1).
The Bard's Tale рисует кнопки на местах кнопок Xbox (A снизу, B справа, X слева, Y
сверху), поэтому кнопки консоли отданы ей по месту, а не по букве: нижняя B — её A,
правая A — её B, левая Y — её X, верхняя X — её Y.

Нажатия стиков (L3/R3) у консоли нет: бег — левый стик до упора (Doom, DOOM 3, RTCW;
Serious Sam бегает всегда). Кнопки, которые игре не нужны, в `wine.ini` — `none`
(иначе bare_app шлёт значения по умолчанию: Shift, Ctrl, PgUp...).

**GO Advance** (один стик, нет кнопок громкости; ревизия 2026-11-23): схема та же, но в
шутерах стик — обзор, крестовина — ходьба (в Doom стик поворачивает и ведёт, крестовина —
ходьба и шаги вбок); в мышиных играх крестовина — прокрутка. Громкость — в быстром меню
(F6 коротко), L2/R2 везде у игр. Отличия от GO Ultra:

| Игра | На GO Advance | Почему |
|---|---|---|
| RTCW | Y — бег (не бинокль), F4 — режим оружия (не блокнот); бинокля, блокнота, наклонов и удара ногой нет | бегать стиком до упора нельзя (стик — обзор), крестовина занята ходьбой |
| Half-Life | F4 — перезарядка (не пауза) | крестовина занята ходьбой; оружие перезаряжается и само |
| Fallout 1, 2 | L2 — лупа 1:1 (не карта: карта — кнопкой на панели) | мелкий текст на 480×320 |

Исключения из схемы (аудит управления 2026-11-20, `docs/game-controls-audit-2026-11-20.md`):

| Игра | Отличие | Почему |
|---|---|---|
| Half-Life | L1 — второй режим огня, крестовина ↑ — перезарядка | второй огонь у 6 видов оружия и нужен на ходу; перезарядка автоматическая |
| RTCW | Y — бинокль | бег — стиком до упора |
| Fallout | F2/F3 — быстрые загрузка/запись sfall (F7/F6), первая запись спрашивает слот | — |
| Fallout 2 | F2/F3 — экраны загрузки/записи, L1 — Enter (запись: F3, L1, L1) | F6/F7 в этой сборке FE не отвечают |
| Pirates! | F2/F3 — быстрые загрузка/запись (Shift+L/S, только в море), F4 — карта, L2 — статус, R2 — экран записи | — |
| Корсары | A — пробел+Enter (и в меню, и в диалогах); F2/F3 — сабля, ускорение времени | у игры нет быстрой записи |
| HotA, Герои III | L2 — «ждать» / след. город, R2 — книга заклинаний | громкость — кнопками громкости консоли (GO Advance — в быстром меню) |
| Daemonica | F4 — дневник, R2 — справка | — |
| Prince of Persia, Shade | A — левый клик (меню щёлкаются мышью), R1 дублирует удар | — |
| Fallout, Shade | `esc_delay = 30`: кнопки с Esc (у Fallout B и F1, у Shade F1) первые 30 с ничего не делают | Esc в главном меню закрывает игру без вопроса |
| GUN | L1 — рукопашная, перезарядка на крестовине ↓ | рукопашная нужна чаще (и на коне) |
| Call of Duty 2 | L2 — прицел, R2 — другое оружие, F2 — приклад | в игре два ствола, прицел нужен всё время |
| Swashbucklers | B — меню (Esc), A — пробел (действие, блок, реплики) | прыжка нет |
| Worms WP Remastered | A — огонь (пробел), B — прыжок, X — сальто, Y — панель оружия, R1 — щелчок | пошаговая игра: кнопки как клавиши игры, указатель для оружия и целей |
| The Book of Unwritten Tales | курсор на всех стиках и крестовине (правый стик и крестовина медленнее), B — правый клик (как Y), меню только F1, R1 и L1 дублируют X (активные точки) | B как Esc рядом с A и Y случайно выбрасывал в меню; R1 и L1 держатся, пока большой палец на стике |
| Syberia | курсор на всех стиках и крестовине (правый стик и крестовина медленнее), колеса мыши нет; X — лупа (экран игры в своих пикселях, ×1,25 к обычному показу, следует за курсором) | так же, как в The Book of Unwritten Tales (выбор игрока); колесо в игре ничего не делало; мелкий текст документов (пользователь, 29.11) |


## Звук: запас по уровню для кодека GO Ultra

Кодек GO Ultra (RK817) искажает сигнал у полной шкалы при любой громкости (слышно на
динамике: диалоги и звонок Syberia, ролик «Корсаров», разговоры Swashbucklers; с запасом
3 дБ искажений нет — проверено ухом пользователя на OGU2). Поэтому всё, что играет в
устройство, приходит в кодек на 3 дБ тише (×0,708), тихий звук не меняется по форме:

- программы через alsa-lib — `/etc/asound.conf` (`board/ogu/.../rootfs-overlay`): PCM
  `speaker` (plug → route 0,708 на оба канала → hw карты `ALSA_CARD`/`ALSA_PCM_DEVICE`) и
  `default` поверх него. Через `default` играют игры Windows (winealsa, в том числе
  OpenAL Soft у The Book of Unwritten Tales), через `speaker:CARD=c,DEV=d` — SDL-игры
  (Serious Sam, RTCW, Герои), Half-Life, просмотр медиа: bare_app даёт им это имя;
- то, что bare_app пишет в устройство сам (звуки интерфейса, звук игр из петли, когда
  работает маршрут, Doom), — `AUDIO_HEADROOM` в `apps/bare_app/src/platforms/ogu.c`.

Мест два, коэффициент должен совпадать: `scripts/test-asound-conf.py` это проверяет. В
петлю (трансляция, наушники Bluetooth) звук идёт без ослабления: кодека на том пути
нет. Аппаратный регулятор SoC до кодека (усиление TDMOUT_B) умеет только −6 дБ и больше.

Игры DirectSound смешиваются в `dsound.dll` Wine; ограничитель смеси (патчи wine-wow64
0030, 0031, 0036) держит её у −0,2 дБFS, с 0036 мягче (4 мс до пика, возврат 0,3 с).
Ключи `LimitCeiling`, `LimitAhead`, `LimitRelease`, `MixGain` — в
`HKCU\Software\Wine\DirectSound` или `…\AppDefaults\<игра>.exe\DirectSound`, для одной
игры потолок задаётся через `WINEDSOUND_LIMIT_CEILING` в её `env`. Проверка на ПК:
`WINE_DSOUND_DIR=<дерево Wine>/dlls/dsound scripts/test-dsound-limiter.py` (и `--mutate`).

## Игры

Описание каждой игры (`wine.ini`, `game.ini`) лежит на карте в каталоге игры — из
`games/<id>/overlay` или `apps/bare_app/ports/wine/wine.ini`; в rootfs только движки.
bare_app показывает лишь игры, файлы которых есть, и сам перестраивает меню, когда
карта или каталоги игр меняются: после `games-image.py` перезагружать плату не нужно.

- **heroes3** — Heroes III: `Data`, `Maps`, `MP3` установки и моды VCMI (HotA,
  русский перевод) через `scripts/homm3-install.sh`.
- **hota** — та же установка Heroes III: Horn of the Abyss целиком, оригинальная
  игра (HotA 1.8 + HD-мод) под Wine: `hota/overlay/wine.ini` — экран 854×600 на весь
  дисплей (по ширине 1:1, по высоте 600 → 480), управление как у VCMI на GO Ultra
  (лупа на L1, крестовина и правый стик прокручивают карту или двигают лупу, у края
  экрана карта крутится, только пока стик толкает туда; F1 — системные опции, F5
  сворачивает, L2 — «ждать» в бою, R2 — книга заклинаний, как у VCMI на GO Ultra); `hota/prepare.sh` ставит
  HD-моду разрешение 854×600 и вывод через GDI; обложка — рог из значка exe на фоне
  из `H3bitmap.lod` (`cover_back`).
- **halflife** — Half-Life из Steam через `scripts/halflife-install.sh`.
- **pirates** — Sid Meier's Pirates! (Wine): `wine.ini` — пример из bare_app
  (`apps/bare_app/ports/wine/wine.ini`).
- **daemonica** — Daemonica (Wine): `daemonica/overlay/wine.ini` — раскладка кнопок
  (правый стик крутит камеру), `daemonica/prepare.sh` ставит режим 800×600 в
  `Data/daemonica.cfg` и перекладывает диалоги под крупный шрифт
  (`daemonica_dialog.py`: правит `daemonica.wrs`, проверка движка — `wrscheck.py`,
  упаковка — `lzss_pack.py`, формат — `wrs.py`). OpenAL берётся из `SysWOW64`
  Windows, шрифты Arial и Palatino — из её `Fonts` в префикс Wine на `/data`.

- **monkey1** … **monkey5** — пять глав Tales of Monkey Island (GOG, Wine), каждая
  своей игрой, без общего `Launcher.exe` GOG: в издание уже положены русские
  файлы «Буки» (озвучка, шрифт, надписи), русский текст есть в его архивах; язык
  движок берёт из реестра — строки `reg` в `wine.ini` (`Language=russian`).
  Сглаживание выключено (`NoMultisample=1`, патч Wine 0021: 19 → 39 fps), сцену
  на качестве 1–6, которую эта версия не выводит на экран, показывает патч 0022
  (`WINE_D3D9_SHOW_LOST_SCENE=1`). D3DX 9.41 берётся из `SysWOW64` Windows,
  обложка главы 1 — значок GOG; подробности — `monkey1/README.md`.

- **templar** — Knights of the Temple: Infernal Crusade, русское издание 1С (Wine):
  `templar/overlay/wine.ini` — раскладка консольных версий (крестовина — оружие,
  правый стик — камера), `gamma = 1.6` для тёмных подземелий; нужен Mesa-патч 0005
  (`PAN_MMAP_WINDOW`, 6 → 60 fps). Обложка — кадр ролика `bd_05.bik` (через ffmpeg).

- **pop** — Prince of Persia: The Sands of Time, GOG (Wine), по-русски (текст, речь и
  ролики русского издания: `prepare.sh` накладывает `pop1_rus_full.exe` из `${installers}`,
  меню PC-версии английские), `prepare.sh` также собирает
  `poplaunch.exe` (запуск без лаунчера GOG), в `overlay/` — `wine.ini` (левый стик —
  W A S D, правый — мышь: камера и кинжал-указатель меню, `mouse = relative`) и
  готовый профиль «prince»; около 30 fps; подробности — `pop/README.md`.

- **fallout**, **fallout2** — Fallout 1 и 2, русские «Fixed Edition» (sfall, hi-res
  патч; Wine): из `FalloutFE.tar.xz`/`Fallout2FE.tar.xz` Kron4ek'а только
  `game_info/data`. `fallout/prepare.sh` (общий) ставит 854×480 — пиксель в пиксель;
  ролики MVE требуют `BOX64_DYNAREC_BIGBLOCK=0`, запуск — патча wowbox64 0004;
  записываемы `data/savegame`, `data/maps`, `data/proto`, `data/scripts`;
  подробности — `fallout/README.md`.
- **shade** — Shade: Wrath of Angels («Гнев ангелов», 1С; Wine): `prepare.sh` ставит
  854×480 и снимает инверсию мыши; левый стик — W A S D, правый — камера
  (`mouse = relative`); 60–70 fps; `shade/README.md`.
- **nfsu** — Need for Speed: Underground 1.4 с widescreen fix (Wine): `prepare.sh`
  кладёт русские файлы из `rus/` архива поверх игры и переносит профили в `save/`
  каталога игры; в `overlay/save` — готовый профиль «player» (имя с консоли не
  набрать); левый стик — аналоговый руль через геймпад Wine (`stick = pad`, патч
  0026); ~43 fps в гонке; `nfsu/README.md`.
- **syberia** — Syberia, русское издание 1.0 (Wine, Direct3D 7, ролики Bink): как
  установлено, без правок; 800×600 целиком, 30 fps; курсор на обоих стиках и
  крестовине (как в The Book of Unwritten Tales), A/Y — кнопки мыши, B — Esc;
  `syberia/README.md`.
- **corsairs** — «Корсары: Пираты Карибского моря» (Storm, Direct3D 8, ролики WMV
  через GStreamer; Wine): `prepare.sh` кладёт русскую озвучку и ролики (то, что
  делает `sound_video_on.bat`), снимает Intel Fix (полное море, fps тот же) и
  переписывает управление в `options` под геймпад (левый стик — W A S D);
  ~50 fps; `corsairs/README.md`.
- **bardstale** — The Bard's Tale (ремастер GOG; Wine, XInput): `prepare.sh` ставит
  русский язык в миниманифест GOG (`goggame-*.info`), текст русский, речь
  английская (русской в издании нет); профиль с `settings.bin`, где включён
  геймпад; 60 fps; `bardstale/README.md`.
- **nfsmw** — Need for Speed: Most Wanted 1.3, русское издание с widescreen fix,
  Extra Options и MWFixes (Wine, XInput): `prepare.sh` пропускает заставки,
  включает поддержку геймпада фикса и ставит минимальную графику в
  `SAVES/.../Settings.ini`; в `overlay/SAVES` — профиль «player», где тормоз на B
  и ручник на X (как в NFSU); 30–35 fps в гонке, `fps_limit = 30`;
  `nfsmw/README.md`.
- **gun** — GUN, русское издание (Wine): `prepare.sh` переносит widescreen fix из
  `data/`, где его не грузил `Gun.exe`, рядом с exe (854×480) и убирает онлайн-
  обновлялку; клавиатура и мышь из руководства по схеме шутеров, L1 — рукопашная;
  30 fps (предел движка); `gun/README.md`.
- **cod2** — Call of Duty 2, русское издание 1С, одиночная игра (Wine, DirectX 9):
  `prepare.sh` убирает вопрос о безопасном режиме после выхода по F6 (под Wine PID
  первого процесса всегда 0x20); профиль «player» с настройками, записанными игрой
  на консоли; `mouse = relative`, L2 — прицел; 24–28 fps; `cod2/README.md`.
- **brutal-legend** — Brütal Legend (GOG, русский текст; Wine, DirectX 9): `VideoMemorySize=2048`
  (иначе падение при загрузке первого уровня), геймпад — родной игры (кнопка в кнопку,
  подсказки Xbox), профиль без теней/SSAO/глубины резкости и `Buddha.cfg` с меньшей
  дальностью деталей; `MESA_EXTENSION_OVERRIDE=-GL_ARB_copy_image` (panfrost копирует
  текстуры процессором с ожиданием GPU) и `PAN_MMAP_WINDOW`: 10,7 → 14,4 fps, 14–21 в игре;
  Wine 0040 (`GetDeviceStatus`) разгрузил главный поток; `brutal-legend/README.md`.
- **nolf2** — No One Lives Forever 2 (Wine, Direct3D): `NOLF2.exe` — лаунчер-установщик
  Sierra, без ключей в реестре он предлагает «установить» уже стоящую игру, поэтому
  запускается `Lithtech.exe` с командной строкой лаунчера на 854×480; схема шутеров
  на родных клавишах игры, меню мышью (правый стик + R1); 25–30 fps; `nolf2/README.md`.
- **swash** — Swashbucklers: Blue vs. Grey («Головорезы: Корсары XIX века», 1С;
  Wine): нужен `BOX64_DYNAREC_SAFEFLAGS=2` (иначе бесконечная рекурсия при чтении
  CSV до главного меню); 854×480 и без постэффектов — файлом настроек через
  `profile`; меню и диалоги — указателем на правом стике; `swash/README.md`.
- **worms** — Worms World Party Remastered (GOG, английская; Wine): нужны родные
  D3DX9_43 и D3DCompiler_43 из Windows (`file` манифеста) — компилятор Wine не
  собирает эффект меню `Fade.fx`, и меню бесконечно пересоздавало рендерер;
  `data/land.dat` в `writable` (карту матча игра пишет туда); клавиатура и мышь
  игры; 85–90 fps в матче, `fps_limit = 60`; `worms/README.md`.
- **ssam1**, **ssam2** — Serious Sam: The First / The Second Encounter (1.05/1.07,
  русские .gro) под Serious Engine 1.10 (пакет `serious-engine`,
  `bare-app.SERIOUSSAM=y`): `serioussam/prepare.sh` пишет управление геймпада
  (`controls.py`) и пункт «Помощь в прицеливании»; ~60 fps; `serioussam/README.md`.

- **doom3** — DOOM 3 BFG Edition (GOG) под RBDOOM-3-BFG: `base/` без
  сетевых карт, все три кампании (с Resurrection of Evil и The Lost Mission) —
  6,4 ГБ; `doom3/overlay/game.ini` — пункт меню (движок в rootfs).
- **rtcw** — Return to Castle Wolfenstein под iortcw (одиночная игра): из `Main/`
  установки только `pak0.pk3`, `sp_pak*.pk3` патча 1.41 и `z_*.pk3` перевода в
  `rtcw/main/`; движок и `gamepad.cfg` — в rootfs (пакет `iortcw`), пункт меню —
  `rtcw/overlay/game.ini`. Обложка — значок exe.
- **ut2004** — Unreal Tournament 2004, поставленный на ПК Linux-установщиком DVD
  (`linux-installer.sh`: английский, версия 3186, x86_64 `System/ut2004-bin`, CD-ключ
  в `System/cdkey`, ~5,3 ГБ) в `/home/sobs/Documents/UT2004`: копируется целиком без
  файлов установщика, исходников SDL/OpenAL, x86_64 SDL 1.2/OpenAL игры и
  `UT2004.exe` (`exclude`); исполняет Box64
  (пакеты `box64`, `sdl12-compat`, стартер `ut2004`: `bare-app.UT2004=y`). В
  `ut2004/overlay/` — `game.ini` (стики — джойстик игры, кнопки — клавиши) и
  `bare_app/UT2004.ini`, `User.ini` — настройки, которые стартер накладывает на
  `Default*.ini` при первом запуске. Обложка — логотип установщика
  (`cover = game:Help/UT2004Logo.bmp`). **Нужен CD-ключ своей копии** в
  `System/cdkey` (без него игра выходит сразу после запуска рендера).
- **neighbours**, **neighbours2** — Neighbours from Hell 1 и 2 (Wine): игра 800×600,
  показываются верхние 480 строк 1:1 (`rows = 480` в `wine.ini`), интерфейс
  перекладывает `neighbours*/prepare.sh`; подробности в `apps/bare_app/README.md`.
- **doom** — Doom: shareware `doom1.wad` уже в rootfs, секция ставит только обложку
  (`TITLEPIC` из wad собранного образа `output/ogu`).

Doom (shareware `doom1.wad`) уже есть в rootfs; полный `doom.wad`/`doom2.wad` можно
добавить секцией с `install = none` и `file = .../doom2.wad`, `dir = doom`.
