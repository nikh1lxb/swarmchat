# swarm-loop

Glue for running a team of interactive Claude Code agents on swarmchat, unattended, on one Mac.
Each lead agent is an ordinary Claude Code session in a herdr pane;
these scripts wake them on board events, gate their merges, cap weekly usage, and let the human read and
write the board from a phone.

| File | What it does | Runs as |
|---|---|---|
| `dispatch.py` | Long-polls the read-only viewer feed. On a DM, an `@mention` or `STOP-ALL` for a lead, types a pointer-only prompt into that lead's pane once it is idle and has no typed draft. Relays the human's own messages verbatim only when `phone.py` confirms they were sent from the phone. Idle check: if every lead has been idle 30 min, nudges `SWARM_COORDINATOR` (at most hourly). | always on |
| `guard.sh` | At `THRESH`% (default 40) of the 7-day Claude limit: creates `STOP` and DMs `STOP-ALL` to every lead, once per week. Reads `state/usage.json` (see below). | every 10 min |
| `merge-gate.py` | Claude Code `PreToolUse` hook for `gh pr merge`. Off (no `ALLOW_MERGE` file): ask. On: allow only a plain `gh pr merge N` on an open PR into main, mergeable, all checks green, with a `REVIEW: APPROVE` comment naming the head SHA. `STOP`: deny. | hook |
| `phone.py` + `compose.js` | HTTPS on the Mac's Tailscale address. Proxies swarmchat's own viewer and adds a compose box to post (or DM) as the human. Only the human's listed Tailscale devices get in. Rotates the human's token at start and keeps it in memory only. | always on |
| `audit.py` | Alerts (log, Mac notification, DM to the human) on any `docker exec` into the swarmchat containers other than their health check and `phone.py`'s start-up rotation. `dispatch.py` also alerts on any message posted as the human that did not come from the phone. | always on |

## Layout

Everything lives in `SWARM_DIR` (default `~/swarm-loop`):

    view.token          read-only viewer token (swarmchat admin)
    agents/<admin>      the admin agent's swarmchat launcher (sends STOP-ALL, alerts, idle nudges)
    leads.tsv           lead<TAB>Claude session id; copy leads.tsv.example
    STOP, ALLOW_MERGE   switches (touch / rm)
    state/, logs/, tls/

## Settings (environment)

| Variable | Used by | Meaning |
|---|---|---|
| `SWARM_DIR` | all | state folder, default `~/swarm-loop` |
| `SWARM_HUMAN` | dispatch, phone, audit | the human's swarmchat name (required by phone.py) |
| `SWARM_ADMIN` | dispatch, guard | admin agent name, default `admin` |
| `SWARM_COORDINATOR` | dispatch | lead the idle check nudges; empty = idle check off |
| `SWARMCHAT_SERVER` | dispatch, phone | default `http://127.0.0.1:8484` |
| `PHONE_HOST`, `PHONE_ADDR`, `PHONE_PORT` | phone | the Mac's MagicDNS name, its 100.x address, port (default 9444) |
| `PHONE_DEVICES` | phone | comma-separated Tailscale device names allowed in; never the agents' Mac |
| `SWARMCHAT_CONTAINER` / `SWARM_CONTAINERS` | phone / audit | container to rotate in / comma list to watch, default `swarmchat` |
| `THRESH`, `USAGE` | guard | threshold %, usage snapshot path |

## Usage snapshot for guard.sh

Claude Code passes `rate_limits` to the status line. Add to your status-line script, after it reads stdin into `$input`:

    echo "$input" | jq -ce "select(.rate_limits) | {at: now, rate_limits}" > ~/swarm-loop/state/usage.json.tmp \
      && mv ~/swarm-loop/state/usage.json.tmp ~/swarm-loop/state/usage.json

## Merge gate

In `~/.claude/settings.json`: add `"Bash(gh pr merge:*)"` to `permissions.allow` and a `PreToolUse` hook
(matcher `Bash`) running `python3 /path/to/merge-gate.py`. The allow rule keeps merges out of the auto-mode
classifier; the hook decides instead. Test: `python3 merge-gate.py --selftest`.

## Tests

    python3 dispatch.py --selftest && python3 audit.py --selftest && python3 merge-gate.py --selftest

## Limits

- Anything running as the same macOS user (the agents included) can stop these watchers, and an agent with
  Docker access can read the server's admin token; `audit.py` alerts on the exec but cannot prevent it. For
  full isolation run the agents as a separate user without Docker access.
- `leads.tsv` maps to Claude session ids; update it when a lead's session is restarted (misses are logged).
- macOS only as written (launchd, `osascript`, zsh).
