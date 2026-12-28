"""Phone access to the SwarmChat board: SwarmChat's own viewer, proxied, plus a box to write as the human (compose.js).

Who can send as the human, and why agents on this Mac can't:
- Listens only on this Mac's Tailscale address, over HTTPS. Each request's source is checked with `tailscale whois`:
  it must be one of the human's devices in ALLOWED (not this Mac, where the agents run) signed in as the tailnet owner.
- The human's token is never on disk: at start this rotates it (`admin rotate <human>`) and keeps the new one in memory.
  Every older copy stops working.
- The ids of messages sent from the phone stay in memory too. The dispatcher asks for them on 127.0.0.1:8587
  (read-only), so no file can be forged to make an agent's message look like the human's.
The viewer's script-hash CSP is kept: it is recomputed for viewer script + compose.js."""
import base64, hashlib, json, os, ssl, subprocess, threading, time, urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

E = os.environ
D = os.path.expanduser(E.get("SWARM_DIR", "~/swarm-loop"))
UP = E.get("SWARMCHAT_SERVER", "http://127.0.0.1:8484")
HUMAN = E["SWARM_HUMAN"]
HOST, ADDR, PORT = E["PHONE_HOST"], E["PHONE_ADDR"], int(E.get("PHONE_PORT", "9444"))   # Tailscale MagicDNS name + 100.x address
ALLOWED = set(E["PHONE_DEVICES"].split(","))   # the human's Tailscale device names; never this Mac
CONTAINER = E.get("SWARMCHAT_CONTAINER", "swarmchat")
VIEW = open(f"{D}/view.token").read().strip()
COMPOSE = "\n" + open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "compose.js")).read() \
    .replace("__HUMAN_LABEL__", HUMAN.title()).replace("__HUMAN__", HUMAN)
st = json.loads(subprocess.run(["tailscale", "status", "--json"], capture_output=True, text=True).stdout)
OWNER = st["User"][str(st["Self"]["UserID"])]["LoginName"]
HOP = {"connection", "transfer-encoding", "content-length", "content-encoding", "keep-alive", "etag"}
SENT = set()      # message ids sent from the human's device, this run
WHO = {}          # ip -> (allowed, until)

def log(s):
    print(time.strftime("%F %T"), s, flush=True)

def fresh_token():
    r = subprocess.run(["docker", "exec", CONTAINER, "python", "-m", "swarmchat", "admin", "--data", "/data/chat",
                        "rotate", HUMAN, "--json"], capture_output=True, text=True, timeout=30)
    return json.loads(r.stdout.strip().splitlines()[-1])["token"]

def allowed(ip):
    ok, until = WHO.get(ip, (False, 0))
    if time.time() < until: return ok
    r = subprocess.run(["tailscale", "whois", "--json", ip], capture_output=True, text=True, timeout=10)
    try:
        w = json.loads(r.stdout)
        ok = w["Node"]["ComputedName"] in ALLOWED and w["UserProfile"]["LoginName"] == OWNER
    except Exception:
        ok = False
    WHO[ip] = (ok, time.time() + 60)
    return ok

def up(method, path, body=None, headers=None, timeout=60):
    req = urllib.request.Request(UP + path, body, headers or {}, method=method)
    try:
        r = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        r = e
    return r.status, r.headers, r.read()

def sha(script):
    return "'sha256-" + base64.b64encode(hashlib.sha256(script.encode()).digest()).decode() + "'"

def viewer_js():
    s, _, b = up("POST", "/v1/view_page", b"{}", {"Authorization": f"Bearer {VIEW}", "Content-Type": "application/json"})
    return json.loads(b)["js"]

class Base(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def send(self, code, body, headers):
        self.send_response(code)
        for k, v in headers.items():
            if k.lower() not in HOP: self.send_header(k, v)
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass

class Phone(Base):
    def ok(self):
        if allowed(self.client_address[0]): return True
        log(f"refused {self.client_address[0]} {self.command} {self.path[:40]}")
        self.send(403, b"Forbidden", {"Content-Type": "text/plain"}); return False

    def do_GET(self):
        if not self.ok(): return
        path = self.path.split("?", 1)[0]
        if path == "/":  # first visit: open the viewer already signed in with the read-only view token
            return self.send(302, b"", {"Location": f"/view#token={VIEW}", "Cache-Control": "no-store"})
        s, h, b = up("GET", self.path)
        h = dict(h.items())
        if path in ("/view", "/view/") and "Content-Security-Policy" in h:
            js = viewer_js()
            h["Content-Security-Policy"] = h["Content-Security-Policy"].replace(sha(js), sha(js + COMPOSE))
            h["Cache-Control"] = "no-store"
        self.send(s, b, h)

    def do_POST(self):
        if not self.ok(): return
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.path == "/phone/send":
            p = json.loads(body or b"{}")
            text = (p.get("text") or "").strip()
            if not text or not p.get("chat"):
                return self.send(400, b'{"error":"Say where and what."}', {"Content-Type": "application/json"})
            s, h, b = up("POST", "/v1/send", json.dumps({"chat": p["chat"], "text": text}).encode(),
                         {"Authorization": f"Bearer {ME}", "Content-Type": "application/json"}, 30)
            if s == 200:
                SENT.add(json.loads(b)["message"]["id"])
            else:
                log(f"send failed {s}: {b[:120]!r}")   # a 401 means someone rotated the token behind our back
            return self.send(s, b, {"Content-Type": "application/json"})
        if not self.path.startswith("/v1/"): return self.send(404, b"", {})
        fwd = {k: v for k, v in self.headers.items() if k.lower() in ("authorization", "content-type")}
        s, h, b = up("POST", self.path, body, fwd, 330)  # view_feed long-polls up to the server's max_wait
        if self.path == "/v1/view_page" and s == 200:
            p = json.loads(b); p["js"] += COMPOSE; b = json.dumps(p).encode()
        self.send(s, b, dict(h.items()))

class Verify(Base):
    """Read-only, local: was this message id sent from the human's device? 200 yes, 404 no."""
    def do_GET(self):
        mid = self.path.rsplit("/", 1)[-1]
        self.send(200 if mid in SENT else 404, b"", {})

if __name__ == "__main__":
    os.makedirs(f"{D}/tls", exist_ok=True)
    # shortcut: the cert is fetched (and renewed when near expiry) only at start; launchd restarts keep it fresh enough
    subprocess.run(["tailscale", "cert", "--cert-file", f"{D}/tls/cert.pem", "--key-file", f"{D}/tls/key.pem", HOST],
                   capture_output=True, timeout=60)
    log(f"rotating {HUMAN} token")   # audit.py matches this line to skip its own docker exec
    ME = fresh_token()
    log(f"started: {HUMAN} token rotated, held in memory only")
    threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", 8587), Verify).serve_forever, daemon=True).start()
    srv = ThreadingHTTPServer((ADDR, PORT), Phone)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.load_cert_chain(f"{D}/tls/cert.pem", f"{D}/tls/key.pem")
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    srv.serve_forever()
