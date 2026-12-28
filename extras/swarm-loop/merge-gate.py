#!/usr/bin/env python3
"""PreToolUse hook (Bash): the gate for `gh pr merge`. A permissions.allow rule lets merges skip the auto-mode
classifier; this hook decides instead. Manual switch: `touch ~/swarm-loop/ALLOW_MERGE` (on) / `rm` it (off).
  off              -> ask (the human approves in the pane, as before)
  STOP present     -> deny
  on               -> allow only a plain `gh pr merge N [--merge|--squash|--rebase] [--delete-branch]` on an open PR
                      into main, mergeable, all checks green, with a `REVIEW: APPROVE` review/comment at the head.
Test: python3 merge-gate.py --selftest"""
import json, os, re, subprocess, sys, time

D = os.path.expanduser(os.environ.get("SWARM_DIR", "~/swarm-loop"))
PLAIN = re.compile(r"^\s*(?:cd\s+(\S+)\s*&&\s*)?gh\s+pr\s+merge\s+(\d+)((?:\s+--(?:merge|squash|rebase|delete-branch))*)\s*$")

def log(s):
    with open(f"{D}/logs/merge-gate.log", "a") as f: f.write(f"{time.strftime('%F %T')} {s}\n")

def check_pr(n, cwd, retry=True):
    """Return None if the PR may merge, else the reason it may not."""
    r = subprocess.run(["gh", "pr", "view", n, "--json",
                        "state,baseRefName,mergeable,headRefOid,statusCheckRollup,reviews,comments"],
                       capture_output=True, text=True, cwd=cwd, timeout=30)
    if r.returncode: return f"gh pr view {n} failed: {r.stderr.strip()[:120]}"
    p = json.loads(r.stdout)
    if p["state"] != "OPEN": return f"PR {n} is {p['state']}"
    if p["baseRefName"] != "main": return f"PR {n} targets {p['baseRefName']}, not main"
    if p["mergeable"] == "UNKNOWN" and retry:  # GitHub computes this lazily; the first view kicks it off
        time.sleep(4); return check_pr(n, cwd, False)
    if p["mergeable"] != "MERGEABLE": return f"PR {n} mergeable={p['mergeable']}"
    checks = [c.get("conclusion") or c.get("status") for c in p.get("statusCheckRollup") or []]
    bad = [c for c in checks if c not in ("SUCCESS", "SKIPPED", "NEUTRAL")]
    if not checks or bad: return f"PR {n} checks not all green: {checks or 'none'}"
    head = p["headRefOid"][:7]
    approvals = [b for b in [x.get("body") or "" for x in p["reviews"] + p["comments"]] if b.startswith("REVIEW: APPROVE")]
    if not approvals: return f"PR {n} has no 'REVIEW: APPROVE'"
    # the approval must name the current head, so a push after review needs a fresh approve
    if not any(head in b for b in approvals): return f"PR {n} approval does not name head {head}; re-review needed"
    return None

def decide(cmd, cwd, check=check_pr):
    if not re.search(r"(^|[;&|(`]|\$\()\s*gh\s+pr\s+merge\b", cmd): return None  # run as a command, not quoted text
    if os.path.exists(f"{D}/STOP"): return "deny", "STOP-ALL in effect: no merges until the human resumes."
    if not os.path.exists(f"{D}/ALLOW_MERGE"):
        return "ask", "Merge gate is off (approve here, or `touch ~/swarm-loop/ALLOW_MERGE` to allow unattended merges)."
    m = PLAIN.match(cmd)
    if not m: return "deny", "Merge gate: run the merge alone, as `gh pr merge <N> --merge` (no --admin/--auto, no chained commands)."
    # check the PR in the repo the merge runs in: a leading `cd <dir> &&` wins over the session cwd
    if m.group(1): cwd = os.path.join(cwd, os.path.expanduser(m.group(1)))
    why = check(m.group(2), cwd)
    return ("deny", f"Merge gate: {why}.") if why else ("allow", f"Merge gate passed for PR {m.group(2)}: green, approved at head.")

def main():
    ev = json.load(sys.stdin)
    cmd = (ev.get("tool_input") or {}).get("command") or ""
    try:
        d = decide(cmd, ev.get("cwd") or os.getcwd())
    except Exception as e:  # never let a gate crash turn into a silent allow
        d = ("deny", f"Merge gate error: {e}")
    if not d: return
    log(f"{d[0]} session={ev.get('session_id','?')[:8]} cmd={cmd[:160]!r} :: {d[1]}")
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                      "permissionDecision": d[0], "permissionDecisionReason": d[1]}}))

if __name__ == "__main__":
    if "--selftest" in sys.argv:
        import tempfile; D = tempfile.mkdtemp(); ok = lambda n, c: None; no = lambda n, c: "checks red"
        assert decide("ls", ".") is None
        assert decide('grep "gh pr merge" notes.md', ".") is None
        assert decide("x=1; gh pr merge 5", ".", ok)[0] == "ask"
        assert decide("gh pr merge 5 --merge", ".", ok)[0] == "ask"
        open(f"{D}/ALLOW_MERGE", "w").close()
        assert decide("gh pr merge 5 --merge", ".", ok)[0] == "allow"
        assert decide("cd ~/x && gh pr merge 5 --squash --delete-branch", ".", ok)[0] == "allow"
        seen = []; spy = lambda n, c: seen.append((n, c))
        decide("cd ~/repo-b && gh pr merge 29 --merge", "/repo/a", spy)
        assert seen[-1] == ("29", os.path.expanduser("~/repo-b")), seen
        decide("gh pr merge 7 --merge", "/repo/a", spy)
        assert seen[-1] == ("7", "/repo/a"), seen
        assert decide("gh pr merge 5 --merge", ".", no)[0] == "deny"
        assert decide("gh pr merge 5 --admin", ".", ok)[0] == "deny"
        assert decide("gh pr merge 5 --merge && rm -rf x", ".", ok)[0] == "deny"
        assert decide("gh pr merge 5 --merge; git push -f", ".", ok)[0] == "deny"
        open(f"{D}/STOP", "w").close()
        assert decide("gh pr merge 5 --merge", ".", ok)[0] == "deny"
        print("selftest ok"); sys.exit()
    main()
