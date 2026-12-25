#
# ~/.bashrc
#

# If not running interactively, don't do anything
[[ $- != *i* ]] && return

export DRIFT_TIMEOUT=120
eval "$(drift shell-init bash)"

alias ls='ls --color=auto'
alias grep='grep --color=auto'
alias pass20='pwgen 20 1 -y'
alias ytbest='yt-dlp -f "bestvideo+bestaudio" --cookies ~/video/cook2.txt'
alias clock='clock-rs  -c "#e99ac4"'
# ── Приглашение в стиле Kali Linux ──────────────────────────────
# ┌──(user💀host)-[~]
# └─$ 
# Иконка между пользователем и хостом (Nerd Font). Варианты:           @  ㉿  ⚡  ✦
# Сменить можно на лету: __kali_icon='@'  (следующая строка приглашения уже обновится)
__kali_icon=''

__kali_prompt() {
    local blue='\[\e[38;2;95;135;175m\]'   # сине-серые скобки
    local red='\[\e[1;38;2;215;95;75m\]'    # жирный красно-терракотовый
    local icon_color='\[\e[38;2;23;147;209m\]'  # фирменный синий Arch для иконки
    local reset='\[\e[0m\]'
    PS1="${blue}┌──${reset}(${red}\u${reset} ${icon_color}${__kali_icon}${reset} ${red}\h${reset}${blue})-[${reset}\w${blue}]${reset}\n${blue}└─${red}\\\$${reset} "
}
__kali_prompt
case ";$PROMPT_COMMAND;" in
    *";__kali_prompt;"*) ;;
    *) PROMPT_COMMAND="__kali_prompt${PROMPT_COMMAND:+;$PROMPT_COMMAND}" ;;
esac

# >>> conda initialize >>>
# !! Contents within this block are managed by 'conda init' !!
__conda_setup="$('/home/user/miniconda3/bin/conda' 'shell.bash' 'hook' 2> /dev/null)"
if [ $? -eq 0 ]; then
    eval "$__conda_setup"
else
    if [ -f "/home/user/miniconda3/etc/profile.d/conda.sh" ]; then
        . "/home/user/miniconda3/etc/profile.d/conda.sh"
    else
        export PATH="/home/user/miniconda3/bin:$PATH"
    fi
fi
unset __conda_setup
# <<< conda initialize <<<

export PATH="$HOME/.local/bin:$PATH"
export PATH="$HOME/.local/bin:$PATH"
