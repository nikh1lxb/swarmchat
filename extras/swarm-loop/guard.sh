#!/bin/zsh
# Weekly-usage guard: at >= THRESH% of the 7-day Claude limit, stop the loops and tell every lead once per week.
# Reads state/usage.json, written by ~/.claude/statusline.sh on each status-line render. Run by launchd every 10 min.
set -u
D=${SWARM_DIR:-$HOME/swarm-loop}; THRESH=${THRESH:-40}; USAGE=${USAGE:-$D/state/usage.json}
SC=${SC:-$D/agents/${SWARM_ADMIN:-admin}}; LEADS=(${(f)"$(cut -f1 $D/leads.tsv | grep -v '^#')"})
log() { print -r -- "$(date '+%F %T') $*" >> $D/logs/guard.log; }

[[ -s $USAGE ]] || { log "no usage snapshot yet"; exit 0; }
read pct resets at <<< "$(jq -r '[.rate_limits.seven_day.used_percentage, .rate_limits.seven_day.resets_at, .at] | map(. // 0 | floor) | @tsv' $USAGE)"
age=$(( $(date +%s) - at ))
(( age > 7200 )) && log "warn: snapshot is ${age}s old (no Claude session rendered a status line)"
flag=$D/state/guard-fired-$resets
if (( pct < THRESH )); then log "ok: weekly ${pct}% < ${THRESH}%"; exit 0; fi
[[ -e $flag ]] && exit 0   # already fired this week

touch $D/STOP $flag
msg="STOP-ALL: Claude weekly usage at ${pct}% (guard ${THRESH}%). Save WIP now: commit/push to your branch, update BOARD.md, stop test runs, loops and sub-agents, then stay idle until the human resumes. Squad leads: relay to your squad."
for l in $LEADS; do "$SC" send $l "@${(C)l} $msg" >> $D/logs/guard.log 2>&1 || log "send to $l failed"; done
log "FIRED at ${pct}%: STOP file set, leads told"
