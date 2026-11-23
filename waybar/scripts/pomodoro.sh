#!/usr/bin/env bash
# pomodoro.sh — простой таймер Помодоро для Waybar.
#   ЛКМ — старт/пауза, ПКМ — задать время (диалог yad), СКМ — сброс.
#   По умолчанию 25 мин работа / 5 мин перерыв, фазы идут по кругу.
#   Своё время: "pomodoro.sh set 40" без диалога или ПКМ по модулю.
#   Состояние: scripts/.pomodoro.state (phase end left work)
# Переменные для тестов: POMODORO_STATE, POMODORO_NOW, POMODORO_WORK, POMODORO_BREAK.
set -u

DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
STATE=${POMODORO_STATE:-$DIR/.pomodoro.state}
WORK=${POMODORO_WORK:-1500}
BREAK=${POMODORO_BREAK:-300}
now=${POMODORO_NOW:-$(date +%s)}

load() {
  phase=work end=0 left=0 work=$WORK
  if [[ -r $STATE ]]; then
    read -r phase end left work < "$STATE" || true
  fi
  [[ $phase == work || $phase == break ]] || phase=work
  [[ $end =~ ^[0-9]+$ ]] || end=0
  [[ $left =~ ^[0-9]+$ ]] || left=$work
  [[ $work =~ ^[0-9]+$ ]] && (( work > 0 )) || work=$WORK
  (( left <= 0 )) && left=$work
}

save() { printf '%s %s %s %s\n' "$phase" "$end" "$left" "$work" > "$STATE"; }

duration() { if [[ $1 == work ]]; then echo "$work"; else echo "$BREAK"; fi; }

prompt_minutes() {
  local def=$(( work / 60 )) val=""
  if command -v zenity >/dev/null 2>&1; then
    val=$(zenity --entry --title=Pomodoro --text="Сколько минут работать?" \
          --entry-text="$def" 2>/dev/null) || val=""
  elif command -v rofi >/dev/null 2>&1; then
    val=$(printf '%s\n' "$def" | rofi -dmenu -p "Минут:" 2>/dev/null) || val=""
  fi
  printf '%s' "$val"
}

load

case ${1:-status} in
  toggle)
    if (( end > 0 )); then          # идёт -> пауза
      left=$(( end - now )); (( left < 0 )) && left=0; end=0
    else                            # пауза -> старт
      (( left <= 0 )) && left=$work
      end=$(( now + left ))
    fi
    save ;;
  reset)
    phase=work end=0 left=$work
    save ;;
  set)
    mins=${2:-}
    if [[ -z $mins ]]; then
      mins=$(prompt_minutes)
    fi
    if [[ $mins =~ ^[0-9]+$ ]] && (( 10#$mins >= 1 && 10#$mins <= 600 )); then
      work=$(( 10#$mins * 60 ))
      phase=work left=$work end=$(( now + left ))
      save
    fi ;;
esac

# Догоняем переходы фаз, если модуль не тикал.
changed=0
if (( end > 0 )); then
  while (( now >= end )); do
    if [[ $phase == work ]]; then phase=break; else phase=work; fi
    end=$(( end + $(duration "$phase") ))
    changed=1
  done
  (( changed )) && save
fi

if (( end > 0 )); then
  rem=$(( end - now )) running=1
else
  rem=$left running=0
fi
(( rem < 0 )) && rem=0

mm=$(( rem / 60 )) ss=$(( rem % 60 ))
icon=$(printf '\uf017')
[[ $phase == break ]] && icon=$(printf '\uf0f4')
text="$icon $(printf '%02d:%02d' "$mm" "$ss")"
class=$phase
(( running )) || class="$class paused"

if (( running )); then hint="ЛКМ пауза"; else hint="ЛКМ старт"; fi
tooltip="$phase $(printf '%02d:%02d' "$mm" "$ss") · $hint · ПКМ время · СКМ сброс"

printf '{"text": "%s", "tooltip": "%s", "class": "%s"}\n' "$text" "$tooltip" "$class"
