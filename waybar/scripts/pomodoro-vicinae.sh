#!/usr/bin/env bash
# @vicinae.schemaVersion 1
# @vicinae.title Помодоро: время
# @vicinae.description Задать длительность работы и отдыха
# @vicinae.icon ⏱️
# @vicinae.mode compact
# @vicinae.argument1 { "type": "text", "placeholder": "работа, мин" }
# @vicinae.argument2 { "type": "text", "placeholder": "отдых, мин", "optional": true }

POMODORO="$HOME/.config/waybar/scripts/pomodoro.sh"
work="$1"
rest="${2:-}"

if [[ -n "$rest" ]]; then
  "$POMODORO" set "$work" "$rest" >/dev/null
  echo "работа $work мин · отдых $rest мин"
else
  "$POMODORO" set "$work" >/dev/null
  echo "работа $work мин"
fi
