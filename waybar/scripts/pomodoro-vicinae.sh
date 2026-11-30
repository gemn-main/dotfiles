#!/usr/bin/env bash
# @vicinae.schemaVersion 1
# @vicinae.title Pomodoro: time
# @vicinae.description Pick work and rest time, then start
# @vicinae.icon ⏱️
# @vicinae.mode compact

POMODORO="$HOME/.config/waybar/scripts/pomodoro.sh"

pick() { # $1 — подпись, $2 — максимум минут
  seq 1 "$2" 2>/dev/null | vicinae dmenu -n "Pomodoro" -p "$1" -W 360 -H 420 \
    --no-footer --no-quick-look 2>/dev/null
}

work=$(pick "Work time, min" 240)
[[ $work =~ ^[0-9]+$ ]] && (( 10#$work >= 1 )) || exit 0

rest=$(pick "Rest time, min" 120)
[[ $rest =~ ^[0-9]+$ ]] && (( 10#$rest >= 1 )) || exit 0

"$POMODORO" set "$work" "$rest" >/dev/null
"$POMODORO" start >/dev/null
echo "work ${work} min · rest ${rest} min — started"
