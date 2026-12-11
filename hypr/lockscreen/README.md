# Экран блокировки «Сияние»

Самописный локскрин для Hyprland (Wayland). Выглядит как референс: размытые обои
с сиянием, крупное время, дата и день недели — и ничего больше.

* любая клавиша (или клик) → появляется панель ввода пароля;
* `Esc` или 30 секунд без ввода → панель прячется, снова только часы;
* пароль `15263` (хэш лежит в `lockscreen.py`) → разблокировка;
* неверный пароль → красная панель «Wrong password», можно пробовать ещё;
* все подписи и дата — на английском (`Friday, December 11`).

## Запуск

```
Ctrl+L                                        # биндинг в ~/.config/hypr/hyprland.lua
python3 ~/.config/hypr/lockscreen/lockscreen.py   # вручную
```

Полезное для отладки:

```
python3 .../lockscreen.py --state panel        # сразу открыть поле пароля
python3 .../lockscreen.py --timeout 3          # таймаут 3 секунды
python3 .../lockscreen.py --self-test          # прогнать проверку логики
python3 .../lockscreen.py --demo-text 12345    # заполнить поле (для скриншотов)
python3 .../lockscreen.py --demo-error         # показать состояние ошибки
```

Разблокировать снаружи (если что-то пошло не так): `pkill -USR1 -f lockscreen.py`.
Полная проверка доставки клавиш: `python3 ~/.config/hypr/lockscreen/keytest.py`.

## Файлы

```
~/.config/hypr/lockscreen/
├── lockscreen.py       # сам локскрин (GTK3 + gtk-layer-shell)
├── make_wallpaper.py   # генератор обоев
├── wallpaper.png       # обои 3840x2160
├── background.png      # размытая затемнённая версия — её показывает локскрин
└── README.md
```

Зависимости (уже стоят): `python-gobject`, `gtk3`, `gtk-layer-shell`.

## Пароль

Пароль хранится как sha256. Сменить:

```bash
python3 -c 'import hashlib,sys; print(hashlib.sha256(sys.argv[1].encode()).hexdigest())' НОВЫЙ_ПАРОЛЬ
```

Полученную строку подставить в `PASSWORD_SHA256` в `lockscreen.py`.
(Это «накладной» локскрин, не PAM — пароль проверяется внутри приложения.)

## Таймаут и позиция

* `DEFAULT_TIMEOUT = 10.0` в `lockscreen.py` — секунды до возврата к часам;
* в биндинге можно не трогать код: `... lockscreen.py --timeout 15`;
* блок часов в `View.__init__`: `margin_start`/`margin_top` — отступы в долях
  ширины/высоты монитора; размеры шрифтов — CSS-классы `.time` и `.date`.

## Обои

`python3 ~/.config/hypr/lockscreen/make_wallpaper.py` перерисует `wallpaper.png`
и `background.png` (≈9 секунд). Можно взять любую свою картинку 16:9 и заменить
`background.png` — локскрин просто растянет её на монитор.

## Ctrl+L и конфликты

`Ctrl+L` — глобальный биндинг: в браузере/файловом менеджере он тоже перехватится.
Если мешает — поменяйте строку в `hyprland.lua`:

```lua
hl.bind("CTRL + L", hl.dsp.exec_cmd("python3 " .. home .. "/.config/hypr/lockscreen/lockscreen.py"))
```

## Безопасность (важно)

Это оверлей поверх рабочего стола, а не настоящий session-lock (ext-session-lock):
он забирает клавиатуру и рисуется поверх всего, но не отключает хоткеи Hyprland
(например, `SUPER+Q` всё ещё закроет окно под ним). Пароль — локальный, не PAM.

Старый биндинг `SUPER+L` со штатным `hyprlock` удалён — блокировка теперь только
по `Ctrl+L`. `hyprlock.conf` в `~/.config/hypr/` остался на месте, но не используется.

Если нужен «настоящий» лок с этим видом — это отдельная программа на
ext-session-lock, скажите, сделаем.
