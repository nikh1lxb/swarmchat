"""Audit tripwire: alert on any `docker exec` into the SwarmChat containers, the way to its admin token and data.
The one expected exec is phone.py rotating the human's token as it starts; that is skipped by matching its log line."""
import json, os, re, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dispatch import alert, log, D, HUMAN
CONTAINERS = os.environ.get("SWARM_CONTAINERS", "swarmchat").split(",")

def phone_started_recently(secs=30):
    try: lines = open(f"{D}/logs/phone.log").read().splitlines()
    except FileNotFoundError: return False
    starts = [l[:19] for l in lines if "started:" in l or "rotating" in l]
    return bool(starts) and time.time() - time.mktime(time.strptime(starts[-1], "%Y-%m-%d %H:%M:%S")) < secs

def is_phone_rotate(action):
    return bool(re.search(rf"exec_start: python -m swarmchat admin --data /data/chat rotate {re.escape(HUMAN)} --json$", action))

def healthchecks(names):
    """The containers' own health-check commands, which Docker runs as execs: not a person, not an alert."""
    out = set()
    for n in names:
        r = subprocess.run(["docker", "inspect", "-f", "{{json .Config.Healthcheck}}", n], capture_output=True, text=True)
        try:
            t = json.loads(r.stdout).get("Test") or []
            if t and t[0] in ("CMD", "CMD-SHELL"): out.add(" ".join(t[1:]))
        except Exception: pass
    return out

if __name__ == "__main__":
    if "--selftest" in sys.argv:
        HUMAN = "owner"
        assert is_phone_rotate("exec_start: python -m swarmchat admin --data /data/chat rotate owner --json")
        assert not is_phone_rotate("exec_start: python -m swarmchat admin --data /data/chat rotate admin --json")
        assert not is_phone_rotate("exec_start: cat /data/chat/admin.token")
        print("selftest ok"); sys.exit()
    log("audit up: watching docker exec on swarmchat containers")
    cmd = ["docker", "events", "--filter", "event=exec_start", "--format", "{{.Actor.Attributes.name}}\t{{.Action}}"]
    for c in CONTAINERS: cmd += ["--filter", f"container={c}"]
    health = healthchecks(CONTAINERS)
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True)
    for line in p.stdout:
        name, _, action = line.strip().partition("\t")
        if action.removeprefix("exec_start: ") in health: continue
        if is_phone_rotate(action) and phone_started_recently():
            log(f"expected: phone.py rotated {HUMAN}'s token"); continue
        log(f"exec in {name}: {action}")
        alert(f"docker exec into {name}: {action[:160]}. Someone touched the SwarmChat server directly.")
    sys.exit(1)   # docker events ended (Docker restarted): launchd starts us again
