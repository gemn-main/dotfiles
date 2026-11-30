#!/usr/bin/env bash
# pomodoro.sh — таймер Помодоро для Waybar.
#   ЛКМ — старт/пауза; если время уже вышло — остановить переработку и
#         переключиться на другую фазу (работа <-> отдых), таймер в паузе.
#   ПКМ — задать длительности работы и отдыха (zenity, можно пустое оставить).
#   СКМ — сброс (работа, пауза).
#   По умолчанию 25 мин работа / 5 мин отдых. Фазы сами не переключаются:
#   по нулю таймер уходит в минус и идёт, пока его не остановят.
#   CLI: pomodoro.sh set [работа_мин] [отдых_мин]
#   Состояние: scripts/.pomodoro.state (phase end left work brk)
# Переменные для тестов: POMODORO_STATE, POMODORO_NOW, POMODORO_WORK, POMODORO_BREAK.
set -u

DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
STATE=${POMODORO_STATE:-$DIR/.pomodoro.state}
WORK=${POMODORO_WORK:-1500}
BREAK=${POMODORO_BREAK:-300}
now=${POMODORO_NOW:-$(date +%s)}

load() {
  phase=work end=0 left=0 work=$WORK brk=$BREAK
  if [[ -r $STATE ]]; then
    read -r phase end left work brk < "$STATE" || true
  fi
  [[ $phase == work || $phase == break ]] || phase=work
  [[ $end =~ ^[0-9]+$ ]] || end=0
  [[ $work =~ ^[0-9]+$ ]] && (( work > 0 )) || work=$WORK
  [[ $brk =~ ^[0-9]+$ ]] && (( brk > 0 )) || brk=$BREAK
  [[ $left =~ ^[0-9]+$ ]] || left=0
  (( left <= 0 )) && left=$(duration "$phase")
}

save() { printf '%s %s %s %s %s\n' "$phase" "$end" "$left" "$work" "$brk" > "$STATE"; }

duration() { if [[ $1 == work ]]; then echo "$work"; else echo "$brk"; fi; }

# Компактный ввод в стиле rofi: одно поле, текущее значение — как подсказка.
prompt_value() { # $1 — подпись, $2 — текущее значение (мин)
  printf '%s\n' "$2" | rofi -dmenu -l 1 -p "$1" \
    -theme-str 'window { width: 20em; height: 140px; padding: 6px; }
                listview { lines: 1; }
                inputbar { padding: 12px; }' 2>/dev/null
}

# Диалог: сначала работа, потом отдых (Enter — оставить как есть).
prompt_durations() {
  local w b
  if command -v rofi >/dev/null 2>&1; then
    w=$(prompt_value "работа, мин" "$(( work / 60 ))") || return 0
    [[ -z $w ]] && return 0
    b=$(prompt_value "отдых, мин" "$(( brk / 60 ))") || return 0
    [[ -z $b ]] && return 0
    printf '%s|%s' "$w" "$b"
  elif command -v zenity >/dev/null 2>&1; then
    w=$(zenity --entry --title=Pomodoro --text="Работа, мин" \
        --entry-text="$(( work / 60 ))" 2>/dev/null) || return 0
    b=$(zenity --entry --title=Pomodoro --text="Отдых, мин" \
        --entry-text="$(( brk / 60 ))" 2>/dev/null) || return 0
    printf '%s|%s' "$w" "$b"
  fi
}

load

case ${1:-status} in
  toggle)
    if (( end > 0 )); then
      if (( now >= end )); then        # переработка -> дальше по фазам
        if [[ $phase == work ]]; then phase=break; else phase=work; fi
        left=$(duration "$phase"); end=0
      else                             # идёт -> пауза
        left=$(( end - now )); end=0
      fi
    else                               # пауза -> старт
      end=$(( now + left ))
    fi
    save ;;
  start)
    phase=work end=$(( now + work )) left=$work
    save ;;
  reset)
    phase=work end=0 left=$work
    save ;;
  set)
    if (( $# >= 2 )); then
      w_min=${2:-} b_min=${3:-}
    else
      out=$(prompt_durations)
      w_min=${out%%|*} b_min=${out#*|}
      [[ $out == "$w_min" ]] && b_min=""
    fi
    chg=0
    if [[ $w_min =~ ^[0-9]+$ ]] && (( 10#$w_min >= 1 && 10#$w_min <= 600 )); then
      work=$(( 10#$w_min * 60 )); chg=1
    fi
    if [[ $b_min =~ ^[0-9]+$ ]] && (( 10#$b_min >= 1 && 10#$b_min <= 600 )); then
      brk=$(( 10#$b_min * 60 )); chg=1
    fi
    (( chg && end == 0 )) && left=$(duration "$phase")
    save ;;
esac

# Длительность -> MM:SS или H:MM:SS, с минусом для переработки.
fmt_rem() {
  local r=$1 sign="" out
  if (( r < 0 )); then sign="-"; r=$(( -r )); fi
  if (( r >= 3600 )); then
    printf '%s%d:%02d:%02d' "$sign" $(( r / 3600 )) $(( (r % 3600) / 60 )) $(( r % 60 ))
  else
    printf '%s%02d:%02d' "$sign" $(( r / 60 )) $(( r % 60 ))
  fi
}

over=0 running=0
if (( end > 0 )); then
  rem=$(( end - now ))
  running=1
  (( rem < 0 )) && over=1
else
  rem=$left
fi

icon=$(printf '\uf017')
[[ $phase == break ]] && icon=$(printf '\uf0f4')
time_str=$(fmt_rem "$rem")
text="$icon $time_str"

class=$phase
(( over )) && class="$class over"
(( running )) || class="$class paused"

if (( over )); then
  label="переработка $(fmt_rem $(( -rem )))"
  hint="ЛКМ дальше"
elif (( running )); then
  label=$phase hint="ЛКМ пауза"
else
  label=$phase hint="ЛКМ старт"
fi
tooltip="$label · $hint · ПКМ время · СКМ сброс"

printf '{"text": "%s", "tooltip": "%s", "class": "%s"}\n' "$text" "$tooltip" "$class"
