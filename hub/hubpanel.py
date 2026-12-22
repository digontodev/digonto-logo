#!/usr/bin/env python3
"""Digonto Sync panel - our own control panel on top of the Syncthing engine (used by the Digonto Sync hub).

Python standard library only. Talks to the local Syncthing REST API.
One shared folder "DigontoSync" for all devices + optional phone camera backups.

Environment (/opt/digonto/sync.env):
  SYNC_USER, SYNC_HASH (pbkdf2_sha256:iter:salt:hash)
  ST_URL (http://127.0.0.1:8384), ST_APIKEY
  SYNC_DIR (/srv/digonto/DigontoSync), CAMERA_DIR (/srv/digonto/PhoneCamera)
  SYNC_PORT (8090), LAN_IP, VPN_IP
"""
import hashlib, hmac, json, os, re, secrets, subprocess, threading, time, urllib.request, urllib.error
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse, quote

E = os.environ
USER = E.get("SYNC_USER", "admin")
HASH = E.get("SYNC_HASH", "")
ST = E.get("ST_URL", "http://127.0.0.1:8384").rstrip("/")
KEY = E.get("ST_APIKEY", "")
SYNC_DIR = E.get("SYNC_DIR", "/srv/digonto/DigontoSync")
CAM_DIR = E.get("CAMERA_DIR", "/srv/digonto/PhoneCamera")
PORT = int(E.get("SYNC_PORT", "8090"))
LAN_IP = E.get("LAN_IP", "")
VPN_IP = E.get("VPN_IP", "")
SETUP_CODE = E.get("SETUP_CODE", "")      # hub: first start - the admin account is made in the browser with this code
ON_SETUP = None                           # hub: fn(user, hash) that saves the new admin account
FID = "digonto-sync"
CONFLICT = re.compile(r"\.sync-conflict-\d{8}-\d{6}-[A-Z0-9]{7}")
sessions, fails = {}, {}
lock = threading.Lock()


# ------------------------------------------------------------------ syncthing api
class STError(Exception):
    pass


def st(method, path, body=None, timeout=15):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(ST + path, data=data, method=method,
                                 headers={"X-API-Key": KEY, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        raise STError(f"engine: {e.code} {e.read().decode(errors='replace').strip()[:200]}")
    except OSError as e:
        raise STError(f"sync engine not reachable ({e})")
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return raw.decode(errors="replace")


def valid_id(i):
    i = (i or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{7}(-[A-Z0-9]{7}){7}", i):
        raise ValueError("not a valid device ID")
    return i


def clean_name(n, maxlen=40):
    n = re.sub(r"[^\w .\-]", "", (n or "").strip())[:maxlen]
    if not n:
        raise ValueError("name required")
    return n


def my_id():
    return st("GET", "/rest/system/status")["myID"]


def folder_cfg(fid=FID):
    return st("GET", f"/rest/config/folders/{quote(fid)}")


def share(dev, on):
    f = folder_cfg()
    devs = [d for d in f["devices"] if d["deviceID"] != dev]
    if on:
        devs.append({"deviceID": dev, "introducedBy": "", "encryptionPassword": ""})
    st("PATCH", f"/rest/config/folders/{FID}", {"devices": devs})


def state():
    me = st("GET", "/rest/system/status")
    ver = st("GET", "/rest/system/version")
    cfg = st("GET", "/rest/config")
    conns = st("GET", "/rest/system/connections").get("connections", {})
    stats = st("GET", "/rest/stats/device") or {}
    myid = me["myID"]
    folders = {f["id"]: f for f in cfg["folders"]}
    main = folders.get(FID)
    shared = {d["deviceID"] for d in main["devices"]} if main else set()
    fstat = st("GET", f"/rest/db/status?folder={FID}") if main else {}
    devices = []
    for d in cfg["devices"]:
        i = d["deviceID"]
        if i == myid:
            continue
        c = conns.get(i, {})
        comp = None
        if i in shared:
            try:
                comp = st("GET", f"/rest/db/completion?folder={FID}&device={i}")
            except STError:
                pass
        devices.append({
            "id": i, "name": d.get("name") or i[:7], "paused": d.get("paused", False),
            "addresses": d.get("addresses", []), "connected": c.get("connected", False),
            "address": c.get("address", ""), "client": c.get("clientVersion", ""),
            "inBytes": c.get("inBytesTotal", 0), "outBytes": c.get("outBytesTotal", 0),
            "lastSeen": (stats.get(i) or {}).get("lastSeen", ""), "shared": i in shared,
            "completion": round(comp["completion"], 1) if comp else None,
            "needBytes": comp.get("needBytes", 0) if comp else 0,
            "cameras": [f["label"] for f in cfg["folders"] if f["id"] != FID and any(x["deviceID"] == i for x in f["devices"])],
        })
    devices.sort(key=lambda x: x["name"].lower())
    pend_dev = []
    for i, p in (st("GET", "/rest/cluster/pending/devices") or {}).items():
        pend_dev.append({"id": i, "name": p.get("name", ""), "address": p.get("address", ""), "time": p.get("time", "")})
    pend_fold = []
    known = {d["deviceID"]: d.get("name", "") for d in cfg["devices"]}
    for fid, p in (st("GET", "/rest/cluster/pending/folders") or {}).items():
        for dev, o in p.get("offeredBy", {}).items():
            if fid in folders:      # already have it, just not shared with this device
                continue
            pend_fold.append({"folder": fid, "label": o.get("label", fid), "device": dev,
                              "deviceName": known.get(dev, dev[:7]), "time": o.get("time", "")})
    cams = []
    for f in cfg["folders"]:
        if f["id"] == FID:
            continue
        try:
            s = st("GET", f"/rest/db/status?folder={quote(f['id'])}")
        except STError:
            s = {}
        cams.append({"id": f["id"], "label": f.get("label", f["id"]), "path": f["path"], "state": s.get("state", "?"),
                     "files": s.get("localFiles", 0), "bytes": s.get("localBytes", 0),
                     "from": [known.get(d["deviceID"], "") for d in f["devices"] if d["deviceID"] != myid]})
    errs = []
    if main:
        try:
            errs = (st("GET", f"/rest/folder/errors?folder={FID}") or {}).get("errors") or []
        except STError:
            pass
    return {
        "me": {"id": myid, "version": ver.get("version", ""), "uptime": me.get("uptime", 0), "lan": LAN_IP, "vpn": VPN_IP},
        "folder": {"path": main["path"] if main else SYNC_DIR, "paused": main.get("paused", False) if main else True,
                   "state": fstat.get("state", "missing"), "files": fstat.get("globalFiles", 0),
                   "dirs": fstat.get("globalDirectories", 0), "bytes": fstat.get("globalBytes", 0),
                   "needBytes": fstat.get("needBytes", 0), "errors": errs[:20]},
        "devices": devices, "pendingDevices": pend_dev, "pendingFolders": pend_fold, "cameras": cams,
    }


def conflicts():
    out = []
    for root, dirs, files in os.walk(SYNC_DIR):
        dirs[:] = [d for d in dirs if d != ".stversions"]
        for fn in files:
            if CONFLICT.search(fn):
                p = os.path.join(root, fn)
                orig = os.path.join(root, CONFLICT.sub("", fn))
                try:
                    s = os.stat(p)
                    o = os.stat(orig) if os.path.exists(orig) else None
                except OSError:
                    continue
                out.append({"path": os.path.relpath(p, SYNC_DIR), "orig": os.path.relpath(orig, SYNC_DIR),
                            "size": s.st_size, "mtime": int(s.st_mtime),
                            "origSize": o.st_size if o else None, "origMtime": int(o.st_mtime) if o else None})
        if len(out) >= 500:
            break
    out.sort(key=lambda x: -x["mtime"])
    return out


def inside(rel):
    p = os.path.realpath(os.path.join(SYNC_DIR, rel))
    if not p.startswith(os.path.realpath(SYNC_DIR) + os.sep):
        raise ValueError("bad path")
    return p


def resolve(rel, keep):
    p = inside(rel)
    if not CONFLICT.search(os.path.basename(p)) or not os.path.isfile(p):
        raise ValueError("not a conflict file")
    orig = os.path.join(os.path.dirname(p), CONFLICT.sub("", os.path.basename(p)))
    if keep == "conflict":
        os.replace(p, orig)
    elif keep == "original":
        os.remove(p)
    else:
        raise ValueError("keep must be conflict or original")
    try:
        st("POST", f"/rest/db/scan?folder={FID}")
    except STError:
        pass


def versions(q):
    v = st("GET", f"/rest/folder/versions?folder={FID}", timeout=60) or {}
    q = (q or "").lower()
    out = []
    for path, lst in v.items():
        if q and q not in path.lower():
            continue
        for x in lst:
            out.append({"path": path, "version": x.get("versionTime", ""), "mtime": x.get("modTime", ""), "size": x.get("size", 0)})
    out.sort(key=lambda x: x["version"], reverse=True)
    return out[:400], len(out)


def activity():
    try:
        ev = st("GET", "/rest/events/disk?since=0&limit=80&timeout=1", timeout=10) or []
    except STError:
        return []
    names = {}
    try:
        names = {d["deviceID"]: d.get("name", "") for d in st("GET", "/rest/config/devices")}
    except STError:
        pass
    out = []
    for e in reversed(ev):
        d = e.get("data", {})
        by = d.get("modifiedBy", "")
        who = "this server" if e.get("type") == "LocalChangeDetected" else next((n for i, n in names.items() if i.startswith(by)), by)
        out.append({"time": e.get("time", "")[:19].replace("T", " "), "action": d.get("action", ""), "type": d.get("type", ""),
                    "path": d.get("path", ""), "folder": d.get("label", d.get("folder", "")), "who": who})
    return out


def qr(text):
    try:
        return subprocess.run(["qrencode", "-t", "SVG", "-m", "2", "-o", "-"], input=text, capture_output=True,
                              text=True, timeout=10).stdout
    except Exception:
        return ""


def client_script(host):
    sid = my_id()
    addrs = []
    for ip in (host, LAN_IP, VPN_IP):
        if ip and f"tcp://{ip}:22000" not in addrs:
            addrs.append(f"tcp://{ip}:22000")
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "client.sh")) as f:
        s = f.read()
    return (s.replace("__SERVER_ID__", sid).replace("__SERVER_ADDRS__", " ".join(addrs))
             .replace("__SERVER_LAN__", LAN_IP or host).replace("__SERVER_VPN__", VPN_IP))


# ------------------------------------------------------------------ actions
def approve(dev, name, address, do_share):
    dev = valid_id(dev)
    # the server never dials a device itself (it could pick the slow VPN path while at home);
    # devices dial the server: home address at home, VPN address away (client net-watch picks it)
    addrs = ["dynamic"]
    st("POST", "/rest/config/devices", {"deviceID": dev, "name": clean_name(name or dev[:7]), "addresses": addrs,
                                         "compression": "metadata", "introducer": False, "autoAcceptFolders": False,
                                         "paused": False})
    if do_share:
        share(dev, True)


def accept_camera(fid, dev, label):
    dev = valid_id(dev)
    if not re.fullmatch(r"[\w.\-]{1,64}", fid or ""):
        raise ValueError("bad folder id")
    names = {d["deviceID"]: d.get("name", "") for d in st("GET", "/rest/config/devices")}
    if dev not in names:
        raise ValueError("approve the device first")
    sub = clean_name(f"{names[dev] or dev[:7]} - {label or fid}", 80)
    path = os.path.join(CAM_DIR, sub)
    os.makedirs(path, exist_ok=True)
    st("POST", "/rest/config/folders", {
        "id": fid, "label": f"Camera - {names[dev] or dev[:7]}", "path": path, "type": "receiveonly",
        "devices": [{"deviceID": dev, "introducedBy": "", "encryptionPassword": ""}],
        "ignoreDelete": True, "fsWatcherEnabled": False, "rescanIntervalS": 3600, "paused": False,
        "versioning": {"type": "", "params": {}}})


# ------------------------------------------------------------------ web
def check_login(u, p):
    try:
        _, it, salt, want = HASH.split(":")
        got = hashlib.pbkdf2_hmac("sha256", p.encode(), bytes.fromhex(salt), int(it)).hex()
    except Exception:
        return False
    return hmac.compare_digest(u, USER) and hmac.compare_digest(got, want)


class H(BaseHTTPRequestHandler):
    server_version = "DigontoSync/1"

    def log_message(self, *a):
        pass

    def authed(self):
        c = cookies.SimpleCookie(self.headers.get("Cookie", ""))
        t = c["ds"].value if "ds" in c else ""
        return bool(sessions.get(t, 0) > time.time())

    def send(self, code, body="", ctype="text/html; charset=utf-8", headers=None):
        b = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)

    def js(self, o, code=200):
        self.send(code, json.dumps(o), "application/json")

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path == "/favicon.svg":
                return self.send(200, LOGO_SVG, "image/svg+xml")
            if u.path == "/login":
                return self.send(200, LOGIN)
            if u.path == "/logout":
                return self.send(302, headers={"Location": "/login", "Set-Cookie": "ds=; Max-Age=0; Path=/"})
            if u.path == "/get/client.sh":      # no login: contains only the public device ID
                host = (self.headers.get("Host") or "").split(":")[0]
                return self.send(200, client_script(host if re.fullmatch(r"[\d.]+", host) else ""), "text/plain; charset=utf-8")
            if u.path == "/get/stglobalignore":  # no login: shared ignore rules, nothing secret
                with open(os.path.join(SYNC_DIR, ".stglobalignore"), "rb") as f:
                    return self.send(200, f.read(), "text/plain; charset=utf-8")
            if not HASH:                        # hub, first start: make the admin account
                if u.path == "/setup":
                    return self.send(200, SETUP.replace("__LOGO__", LOGO_SVG).replace("__E__", "Wrong setup code" if q.get("e") else ""))
                return self.send(302, headers={"Location": "/setup"})
            if not self.authed():
                return self.js({"error": "login"}, 401) if u.path.startswith("/api") else self.send(302, headers={"Location": "/login"})
            if u.path == "/":
                return self.send(200, APP)
            if u.path == "/api/state":
                return self.js(state())
            if u.path == "/api/qr":
                return self.send(200, qr(my_id()), "image/svg+xml")
            if u.path == "/api/conflicts":
                return self.js({"conflicts": conflicts()})
            if u.path == "/api/versions":
                lst, total = versions(q.get("q", ""))
                return self.js({"versions": lst, "total": total})
            if u.path == "/api/activity":
                return self.js({"events": activity()})
        except (STError, ValueError, OSError) as e:
            return self.js({"error": str(e)}, 502)
        self.send(404, "not found", "text/plain")

    def do_POST(self):
        u = urlparse(self.path)
        n = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(min(n, 200000)).decode(errors="replace")
        if u.path == "/setup" and not HASH:
            f = {k: v[0] for k, v in parse_qs(raw).items()}
            if not SETUP_CODE or not hmac.compare_digest(f.get("code", "").strip().upper(), SETUP_CODE.upper()):
                time.sleep(1.5)
                return self.send(302, headers={"Location": "/setup?e=1"})
            user = re.sub(r"[^\w.\-]", "", f.get("user", ""))[:40] or "admin"
            pw = f.get("password", "")
            if len(pw) < 8 or pw != f.get("password2", ""):
                return self.send(400, "The password needs 8 characters or more, typed the same twice. Go back and try again.", "text/plain")
            salt, it = secrets.token_hex(16), 200000
            h = "pbkdf2_sha256:%d:%s:%s" % (it, salt, hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), it).hex())
            if ON_SETUP:
                ON_SETUP(user, h)
            globals().update(USER=user, HASH=h)
            return self.send(302, headers={"Location": "/login"})
        if u.path == "/login":
            ip = self.client_address[0]
            f = {k: v[0] for k, v in parse_qs(raw).items()}
            with lock:
                bad = [t for t in fails.get(ip, []) if t > time.time() - 600]
                fails[ip] = bad
            if len(bad) >= 10:
                return self.send(429, "Too many attempts - wait 10 minutes.", "text/plain")
            if check_login(f.get("user", ""), f.get("password", "")):
                t = secrets.token_urlsafe(32)
                sessions[t] = time.time() + 7 * 86400
                return self.send(302, headers={"Location": "/", "Set-Cookie": f"ds={t}; Max-Age=604800; Path=/; HttpOnly; SameSite=Strict"})
            with lock:
                fails.setdefault(ip, []).append(time.time())
            time.sleep(1.5)
            return self.send(302, headers={"Location": "/login?e=1"})
        if not self.authed():
            return self.js({"error": "login"}, 401)
        if self.headers.get("X-Requested-With") != "DigontoSync":
            return self.js({"error": "bad request"}, 400)
        try:
            b = json.loads(raw or "{}")
            p = u.path
            if p == "/api/device/approve":
                approve(b.get("id"), b.get("name"), b.get("address"), b.get("share", True))
            elif p == "/api/device/add":
                approve(b.get("id"), b.get("name"), "", b.get("share", True))
            elif p == "/api/device/dismiss":
                st("DELETE", f"/rest/cluster/pending/devices?device={quote(valid_id(b.get('id')))}")
            elif p == "/api/device/pause":
                st("PATCH", f"/rest/config/devices/{valid_id(b.get('id'))}", {"paused": bool(b.get("paused"))})
            elif p == "/api/device/rename":
                st("PATCH", f"/rest/config/devices/{valid_id(b.get('id'))}", {"name": clean_name(b.get("name"))})
            elif p == "/api/device/share":
                share(valid_id(b.get("id")), bool(b.get("share")))
            elif p == "/api/device/remove":
                st("DELETE", f"/rest/config/devices/{valid_id(b.get('id'))}")
            elif p == "/api/folder/camera":
                accept_camera(b.get("folder"), b.get("device"), b.get("label"))
            elif p == "/api/folder/dismiss":
                st("DELETE", f"/rest/cluster/pending/folders?folder={quote(b.get('folder', ''))}&device={quote(valid_id(b.get('device')))}")
            elif p == "/api/folder/remove":
                fid = b.get("folder", "")
                if fid == FID:
                    raise ValueError("the main folder cannot be removed here")
                st("DELETE", f"/rest/config/folders/{quote(fid)}")      # files stay on disk
            elif p == "/api/rescan":
                st("POST", f"/rest/db/scan?folder={FID}")
            elif p == "/api/pause":
                st("PATCH", f"/rest/config/folders/{FID}", {"paused": bool(b.get("paused"))})
            elif p == "/api/conflict":
                resolve(b.get("path", ""), b.get("keep"))
            elif p == "/api/restore":
                r = st("POST", f"/rest/folder/versions?folder={FID}", {b.get("path", ""): b.get("version", "")}, timeout=120)
                if r:
                    raise ValueError("; ".join(f"{k}: {v}" for k, v in r.items()))
            else:
                return self.js({"error": "unknown"}, 404)
            return self.js({"ok": True})
        except (STError, ValueError, OSError) as e:
            return self.js({"error": str(e)}, 400)


LOGO_SVG = r"""__LOGO__"""

SETUP = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Digonto Sync hub - setup</title><link rel="icon" href="/favicon.svg">
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#141019;color:#efe8f2;font:15px system-ui,sans-serif}
form{background:#211a29;padding:34px;border-radius:16px;width:340px;border:1px solid #33283d}h1{margin:0 0 8px;font-size:22px;display:flex;align-items:center;gap:10px}h1 svg{width:42px;height:42px}
p{color:#a394ad;font-size:13.5px;margin:0 0 18px}label{font-size:13px;color:#a394ad}
input{width:100%;box-sizing:border-box;margin:6px 0 14px;padding:11px;border-radius:9px;border:1px solid #3a2d45;background:#141019;color:#fff;font-size:15px}
button{width:100%;padding:12px;border:0;border-radius:10px;background:linear-gradient(90deg,#ffb35c,#f0744f 55%,#c2457a);color:#1a0f12;font-weight:700;font-size:15px;cursor:pointer}.e{color:#ef4444;font-size:13px;margin:-6px 0 12px}</style></head>
<body><form method="post" action="/setup"><h1>__LOGO__ Welcome</h1><p>Make the admin account of this Digonto Sync hub. The setup code was shown when the hub was installed (also in the file <b>setup-code.txt</b> in the hub's folder).</p>
<div class="e">__E__</div><label>Setup code</label><input name="code" autocomplete="off" required>
<label>Admin name</label><input name="user" value="admin" required><label>Password (8+ characters)</label><input name="password" type="password" minlength="8" required>
<label>Password again</label><input name="password2" type="password" minlength="8" required><button>Create the account</button></form></body></html>"""


LOGIN = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Digonto Sync</title><link rel="icon" href="/favicon.svg">
<style>body{margin:0;height:100vh;display:grid;place-items:center;background:#141019;color:#efe8f2;font:15px system-ui,sans-serif}
form{background:#211a29;padding:34px;border-radius:16px;width:310px;border:1px solid #33283d}h1{margin:0 0 22px;font-size:22px;display:flex;align-items:center;gap:10px}h1 svg{width:42px;height:42px}h1 span{background:linear-gradient(90deg,#ffb35c,#f0744f 55%,#c2457a);-webkit-background-clip:text;background-clip:text;color:transparent}
input{width:100%;box-sizing:border-box;margin:6px 0 14px;padding:11px;border-radius:9px;border:1px solid #3a2d45;background:#141019;color:#fff;font-size:15px}
button{width:100%;padding:11px;border:0;border-radius:9px;background:linear-gradient(90deg,#ffb35c,#f0744f 55%,#c2457a);color:#fff;font-weight:700;font-size:15px;cursor:pointer}.e{color:#f87171;margin-bottom:10px;display:none}</style></head>
<body><form method="post" action="/login"><h1>"""+LOGO_SVG+"""Digonto <span>Sync</span></h1><div class="e" id="e">Wrong username or password</div>
<label>Username</label><input name="user" autofocus autocomplete="username"><label>Password</label><input name="password" type="password" autocomplete="current-password">
<button>Log in</button></form><script>if(location.search.includes('e=1'))e.style.display='block'</script></body></html>"""

APP = r"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Digonto Sync</title><link rel="icon" href="/favicon.svg">
<style>
:root{--bg:#141019;--card:#211a29;--line:#33283d;--t:#efe8f2;--d:#a394ad;--g:#ff8a5c;--r:#ef4444;--ok:#22c55e;--sy:#10b981}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--t);font:14px system-ui,sans-serif}
header{display:flex;align-items:center;gap:12px;padding:14px 22px;border-bottom:1px solid var(--line);flex-wrap:wrap}
.logo{font-size:19px;font-weight:700;display:flex;align-items:center;gap:10px}.logo svg{width:34px;height:34px}.logo span,.gt{background:linear-gradient(90deg,#ffb35c,#f0744f 55%,#c2457a);-webkit-background-clip:text;background-clip:text;color:transparent}
.sp{flex:1}.dim{color:var(--d)}.mono{font-family:ui-monospace,monospace;font-size:12px;word-break:break-all}
nav{display:flex;gap:4px}nav a{padding:8px 13px;border-radius:9px;color:var(--d);text-decoration:none;cursor:pointer}nav a.on{background:var(--card);color:var(--t)}
nav a .n{background:var(--r);color:#fff;border-radius:9px;padding:0 6px;font-size:11px;margin-left:5px}
button,.btn{background:var(--card);color:var(--t);border:1px solid var(--line);border-radius:9px;padding:8px 13px;cursor:pointer;font-size:13px;text-decoration:none;display:inline-block}
button:hover,.btn:hover{border-color:var(--g)}.pri{background:linear-gradient(90deg,#ffb35c,#f0744f 55%,#c2457a);color:#fff;border-color:transparent;font-weight:700}
.danger:hover{border-color:var(--r);color:var(--r)}button.sm{padding:5px 10px;font-size:12px}
main{max-width:1100px;margin:0 auto;padding:22px}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:14px;margin-bottom:20px}
.stat{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px}.stat b{display:block;font-size:22px;margin-top:4px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px 18px;margin-bottom:12px}
.card h3{margin:0 0 10px;font-size:15px}.alert{border-color:#f59e0b88;background:#2a2015}
.dev{display:grid;grid-template-columns:14px 1.5fr 1.2fr 1.3fr auto;gap:14px;align-items:center}
.dot{width:12px;height:12px;border-radius:50%;background:#4b5563}.dot.on{background:var(--ok);box-shadow:0 0 10px var(--ok)}.dot.pa{background:#f59e0b}
.nm{font-weight:600;font-size:15px}.tag{font-size:11px;border:1px solid var(--line);border-radius:6px;padding:1px 6px;margin-left:6px;color:var(--d)}
.bar{height:6px;background:var(--bg);border-radius:4px;overflow:hidden;margin-top:6px}.bar i{display:block;height:100%;background:linear-gradient(90deg,#10b981,#34d399)}
.acts{display:flex;gap:6px;flex-wrap:wrap;justify-content:flex-end}
table{width:100%;border-collapse:collapse}td,th{text-align:left;padding:8px 6px;border-bottom:1px solid var(--line);vertical-align:top}th{color:var(--d);font-weight:500}
.modal{position:fixed;inset:0;background:#000b;display:none;place-items:center;z-index:10}.box{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:24px;width:min(600px,94vw);max-height:92vh;overflow:auto}
.box h2{margin:0 0 14px;font-size:18px}label{display:block;color:var(--d);margin:10px 0 4px}
input[type=text]{width:100%;padding:10px;border-radius:9px;border:1px solid var(--line);background:var(--bg);color:var(--t);font-size:14px}
.row{display:flex;gap:8px;justify-content:flex-end;margin-top:18px;flex-wrap:wrap}.qr{background:#fff;border-radius:12px;padding:10px;width:230px;margin:6px auto 12px}.qr svg,.qr img{width:100%;height:auto;display:block}
pre{background:var(--bg);border:1px solid var(--line);border-radius:10px;padding:12px;font-size:12px;overflow:auto;white-space:pre-wrap;word-break:break-all;margin:6px 0}
ol{padding-left:20px;line-height:1.7}.empty{text-align:center;color:var(--d);padding:34px}
.state{font-weight:600}.state.idle{color:var(--ok)}.state.syncing,.state.scanning,.state.sync-preparing{color:#38bdf8}.state.error,.state.missing{color:var(--r)}
@media(max-width:760px){.dev{grid-template-columns:14px 1fr auto}.dev .h{display:none}header{padding:12px}main{padding:14px}}
</style></head><body>
<header><div class="logo">__LOGO__Digonto <span>Sync</span></div><div class="sp"></div>
<nav><a data-t="home" class="on">Overview</a><a data-t="conf">Conflicts<span class="n" id="nc" hidden></span></a><a data-t="ver">Versions</a><a data-t="act">Activity</a></nav>
<button class="pri" onclick="addDev()">＋ Add device</button><a class="btn" href="/logout">Log out</a></header>
<main id="main"></main>
<div class="modal" id="m"><div class="box" id="mb"></div></div>
<script>
const H={'X-Requested-With':'DigontoSync','Content-Type':'application/json'};function copyText(t){try{if(navigator.clipboard&&window.isSecureContext)return navigator.clipboard.writeText(t)}catch(e){}const a=document.createElement('textarea');a.value=t;a.setAttribute('readonly','');a.style.position='fixed';a.style.opacity='0';document.body.appendChild(a);a.select();try{document.execCommand('copy')}catch(e){}a.remove();return Promise.resolve()}
const $=id=>document.getElementById(id);let S=null,tab='home';
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt=n=>n<1024?n+' B':n<1048576?(n/1024).toFixed(1)+' KB':n<1073741824?(n/1048576).toFixed(1)+' MB':(n/1073741824).toFixed(2)+' GB';
function ago(t){if(!t)return'never';const d=new Date(t);if(isNaN(d)||d.getFullYear()<2000)return'never';const s=Math.floor((Date.now()-d)/1000);if(s<60)return'just now';if(s<3600)return Math.floor(s/60)+' min ago';if(s<86400)return Math.floor(s/3600)+' h ago';return Math.floor(s/86400)+' days ago'}
const dt=t=>t?new Date(typeof t=='number'?t*1000:t).toLocaleString():'';
async function api(u,b){const r=await fetch(u,b?{method:'POST',headers:H,body:JSON.stringify(b)}:{});if(r.status==401){location='/login';throw 0}
 const j=await r.json();if(j.error){alert(j.error);throw 0}return j}
function modal(h){$('mb').innerHTML=h;$('m').style.display='grid'}function close_(){$('m').style.display='none'}
$('m').onclick=e=>{if(e.target.id=='m')close_()};document.onkeydown=e=>{if(e.key=='Escape')close_()};
document.querySelectorAll('nav a').forEach(a=>a.onclick=()=>{tab=a.dataset.t;document.querySelectorAll('nav a').forEach(x=>x.classList.toggle('on',x==a));render()});
const host=location.hostname;

async function render(){if(tab=='home')return home();if(tab=='conf')return confTab();if(tab=='ver')return verTab('');if(tab=='act')return actTab()}

async function home(){S=await api('/api/state');const f=S.folder,ds=S.devices,on=ds.filter(d=>d.connected).length;let h='';
 if(S.pendingDevices.length)h+='<div class="card alert"><h3>New device wants to connect</h3>'+S.pendingDevices.map(p=>
  '<div class="dev" style="margin:8px 0"><div class="dot pa"></div><div><div class="nm">'+esc(p.name||'unnamed')+'</div><div class="mono dim">'+esc(p.id)+'</div></div><div class="h dim">'+esc(p.address)+'<br>'+ago(p.time)+'</div><div class="h"></div>'
  +'<div class="acts"><button class="pri sm" data-i="'+p.id+'" data-n="'+esc(p.name)+'" data-a="'+esc(p.address)+'" onclick="approve(this.dataset)">Approve</button><button class="sm danger" data-i="'+p.id+'" onclick="dismiss(this.dataset.i)">Ignore</button></div></div>').join('')
  +'<p class="dim" style="margin:6px 0 0">Only approve devices you set up yourself. Approving shares the DigontoSync folder with it.</p></div>';
 if(S.pendingFolders.length)h+='<div class="card alert"><h3>Folder offered by a device</h3>'+S.pendingFolders.map(p=>
  '<div class="dev" style="margin:8px 0"><div class="dot pa"></div><div><div class="nm">'+esc(p.label)+'</div><div class="dim">from '+esc(p.deviceName)+'</div></div><div class="h dim mono">'+esc(p.folder)+'</div><div class="h"></div>'
  +'<div class="acts"><button class="pri sm" data-f="'+esc(p.folder)+'" data-d="'+p.device+'" data-l="'+esc(p.label)+'" onclick="camera(this.dataset)">Accept as camera backup</button><button class="sm danger" data-f="'+esc(p.folder)+'" data-d="'+p.device+'" onclick="dismissF(this.dataset)">Ignore</button></div></div>').join('')
  +'<p class="dim" style="margin:6px 0 0">Camera backup: the server keeps every photo/video, even after you delete it on the phone. Saved in the hub's PhoneCamera folder (not synced to your PCs).</p></div>';
 h+='<div class="stats">'+[['Folder',`<span class="state ${esc(f.state)}">${esc(f.state)}</span>`],['Size',fmt(f.bytes)],['Files',f.files.toLocaleString()+' <small class="dim">in '+f.dirs.toLocaleString()+' folders</small>'],['Devices online',on+' / '+ds.length]]
  .map(([k,v])=>'<div class="stat"><span class="dim">'+k+'</span><b>'+v+'</b></div>').join('')+'</div>';
 h+='<div class="card"><div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap"><h3 style="margin:0">📁 DigontoSync</h3><span class="mono dim">'+esc(f.path)+'</span><div class="sp"></div>'
  +'<button class="sm" onclick="rescan()">Rescan</button><button class="sm" onclick="pauseAll('+(!f.paused)+')">'+(f.paused?'Resume syncing':'Pause syncing')+'</button></div>'
  +(f.needBytes?'<p class="dim">Downloading '+fmt(f.needBytes)+' to the server…</p>':'')
  +(f.errors.length?'<pre style="color:#fca5a5">'+f.errors.map(e=>esc(e.path+': '+e.error)).join('\n')+'</pre>':'')+'</div>';
 h+='<h3 style="margin:22px 0 10px">Devices</h3>';
 h+=ds.length?ds.map(d=>{const st=d.paused?'paused':d.connected?'connected':'last seen '+ago(d.lastSeen);
  const pct=d.completion==null?'':(d.completion>=100?'up to date':d.completion+'% · '+fmt(d.needBytes)+' left');
  return '<div class="card dev"><div class="dot'+(d.paused?' pa':d.connected?' on':'')+'"></div><div><div class="nm">'+esc(d.name)+(d.shared?'':'<span class="tag">not sharing</span>')+(d.cameras.length?'<span class="tag">📷 camera backup</span>':'')+'</div><div class="dim">'+st+'</div></div>'
  +'<div class="h"><div class="dim">'+esc(pct)+'</div>'+(d.completion!=null?'<div class="bar"><i style="width:'+Math.min(100,d.completion)+'%"></i></div>':'')+'</div>'
  +'<div class="h dim">'+(d.connected?esc(d.address.replace(/^tcp:\/\//,''))+'<br>':'')+'↓ '+fmt(d.inBytes)+'  ↑ '+fmt(d.outBytes)+'<br><small>'+esc(d.client)+'</small></div>'
  +'<div class="acts"><button class="sm" data-i="'+d.id+'" onclick="devMenu(this.dataset.i)">Manage</button></div></div>'}).join(''):'<div class="card empty">No devices yet. Click “＋ Add device”.</div>';
 if(S.cameras.length)h+='<h3 style="margin:22px 0 10px">Phone camera backups</h3>'+S.cameras.map(c=>'<div class="card dev"><div class="dot on"></div><div><div class="nm">📷 '+esc(c.label)+'</div><div class="dim mono">'+esc(c.path)+'</div></div><div class="h dim">'+c.files.toLocaleString()+' files · '+fmt(c.bytes)+'</div><div class="h dim">'+esc(c.state)+'</div>'
  +'<div class="acts"><button class="sm danger" data-f="'+esc(c.id)+'" onclick="rmCam(this.dataset.f)">Stop</button></div></div>').join('');
 h+='<p class="dim" style="margin-top:24px">This server: <span class="mono">'+esc(S.me.id)+'</span> · engine '+esc(S.me.version)+'</p>';
 $('main').innerHTML=h;countConf()}

async function countConf(){try{const j=await api('/api/conflicts');const n=j.conflicts.length;$('nc').hidden=!n;$('nc').textContent=n}catch(e){}}
async function approve(d){await api('/api/device/approve',{id:d.i,name:d.n,address:d.a,share:true});home()}
async function dismiss(i){await api('/api/device/dismiss',{id:i});home()}
async function camera(d){if(confirm('Back up "'+d.l+'" from this phone to the server?\nPhotos stay on the server even when deleted on the phone.')){await api('/api/folder/camera',{folder:d.f,device:d.d,label:d.l});home()}}
async function dismissF(d){await api('/api/folder/dismiss',{folder:d.f,device:d.d});home()}
async function rmCam(f){if(confirm('Stop this camera backup? Files already on the server stay where they are.')){await api('/api/folder/remove',{folder:f});home()}}
async function rescan(){await api('/api/rescan',{});setTimeout(home,800)}
async function pauseAll(p){await api('/api/pause',{paused:p});home()}

function devMenu(i){const d=S.devices.find(x=>x.id==i);modal('<h2>'+esc(d.name)+'</h2><div class="mono dim">'+esc(d.id)+'</div>'
 +'<label>Name</label><input type="text" id="dn" value="'+esc(d.name)+'">'
 +'<div class="row" style="justify-content:flex-start"><button id="b1">'+(d.shared?'Stop sharing DigontoSync':'Share DigontoSync')+'</button><button id="b2">'+(d.paused?'Resume':'Pause')+'</button><button class="danger" id="b3">Remove device</button></div>'
 +'<p class="dim">Pause = stop syncing with this device for now. Remove = forget the device (its files stay on it).</p>'
 +'<div class="row"><button onclick="close_()">Close</button><button class="pri" id="b4">Save name</button></div>');
 $('b1').onclick=async()=>{await api('/api/device/share',{id:i,share:!d.shared});close_();home()};
 $('b2').onclick=async()=>{await api('/api/device/pause',{id:i,paused:!d.paused});close_();home()};
 $('b3').onclick=async()=>{if(confirm('Remove '+d.name+'?')){await api('/api/device/remove',{id:i});close_();home()}};
 $('b4').onclick=async()=>{await api('/api/device/rename',{id:i,name:$('dn').value});close_();home()}}

function addDev(){const cmd='curl -fsSL http://'+host+':8091/sync | bash';
 modal('<h2>Add a device</h2>'
 +'<h3>💻 Windows, Mac or Linux</h3><ol><li>Install the <b>Digonto Sync</b> app: <a href="https://github.com/digontodev/digonto-sync/releases/latest" target="_blank">github.com/digontodev/digonto-sync</a> (Intel/AMD and ARM).</li><li>Open it and type this hub\'s address: <b class="mono">'+esc(host)+'</b> (the computer must be on the same network, or on your VPN).</li><li>Click <b>Connect this computer</b>, then come back here and click <b>Approve</b>.</li></ol>'
 +'<p class="dim">Linux or Mac without the app – in a Terminal:</p><pre id="cmd">'+esc(cmd)+'</pre>'
 +'<div class="row" style="justify-content:flex-start;margin-top:6px"><button onclick="copyText($(\'cmd\').textContent);this.textContent=\'Copied ✓\'">Copy command</button></div>'
 +'<h3>📱 Android phone</h3><ol><li>Install <b>digonto-sync-android.apk</b> from the same page.</li><li>Open it, type <b class="mono">'+esc(host)+'</b> and tap <b>Connect</b>.</li><li>Back here: click <b>Approve</b> on the phone. The folder <b>DigontoSync</b> on the phone starts syncing.</li></ol>'
 +'<h3>Add by device ID</h3><label>Device ID</label><input type="text" id="ai" placeholder="XXXXXXX-XXXXXXX-…"><label>Name</label><input type="text" id="an" placeholder="e.g. main-pc">'
 +'<div class="row"><button onclick="close_()">Close</button><button class="pri" id="ab">Add</button></div>');
 $('ab').onclick=async()=>{await api('/api/device/add',{id:$('ai').value,name:$('an').value,share:true});close_();home()}}

async function confTab(){const j=await api('/api/conflicts');const c=j.conflicts;
 $('main').innerHTML='<div class="card"><h3>Conflicts</h3><p class="dim">A conflict happens when the same file was changed on two devices before they synced. Syncthing keeps both: the original name and a “.sync-conflict-…” copy. Pick which one to keep.</p></div>'
 +(c.length?'<div class="card"><table><tr><th>File</th><th>Original</th><th>Conflict copy</th><th></th></tr>'+c.map(x=>'<tr><td class="mono">'+esc(x.orig)+'</td><td class="dim">'+(x.origSize!=null?fmt(x.origSize)+'<br>'+dt(x.origMtime):'missing')+'</td><td class="dim">'+fmt(x.size)+'<br>'+dt(x.mtime)+'</td>'
  +'<td><div class="acts"><button class="sm" data-p="'+esc(x.path)+'" onclick="res(this.dataset.p,\'original\')">Keep original</button><button class="sm" data-p="'+esc(x.path)+'" onclick="res(this.dataset.p,\'conflict\')">Keep conflict copy</button></div></td></tr>').join('')+'</table></div>'
  :'<div class="card empty">✓ No conflicts</div>');countConf()}
async function res(p,k){await api('/api/conflict',{path:p,keep:k});confTab()}

async function verTab(q){$('main').innerHTML='<div class="card"><h3>Old versions</h3><p class="dim">When a file is changed or deleted on any device, the server keeps the old version for 30 days. Restore puts it back everywhere.</p>'
 +'<input type="text" id="vq" placeholder="Search file name…" value="'+esc(q)+'"></div><div id="vl" class="card empty">Loading…</div>';
 $('vq').onkeydown=e=>{if(e.key=='Enter')verTab($('vq').value)};
 const j=await api('/api/versions?q='+encodeURIComponent(q));const v=j.versions;
 $('vl').className='card';$('vl').innerHTML=v.length?'<table><tr><th>File</th><th>Version from</th><th>Size</th><th></th></tr>'+v.map(x=>'<tr><td class="mono">'+esc(x.path)+'</td><td class="dim">'+dt(x.version)+'</td><td class="dim">'+fmt(x.size)+'</td><td><button class="sm" data-p="'+esc(x.path)+'" data-v="'+esc(x.version)+'" onclick="restore(this.dataset)">Restore</button></td></tr>').join('')+'</table>'
  +(j.total>v.length?'<p class="dim">Showing '+v.length+' of '+j.total+'. Search to narrow down.</p>':''):'<div class="empty">No old versions'+(q?' for “'+esc(q)+'”':'')+'</div>'}
async function restore(d){if(confirm('Restore '+d.p+' from '+dt(d.v)+'?\nThe current file is kept as an old version.')){await api('/api/restore',{path:d.p,version:d.v});alert('Restored.');verTab($('vq').value)}}

async function actTab(){const j=await api('/api/activity');const e=j.events;
 $('main').innerHTML='<div class="card"><h3>Recent changes</h3>'+(e.length?'<table><tr><th>Time</th><th>Change</th><th>File</th><th>By</th></tr>'+e.map(x=>'<tr><td class="dim">'+esc(x.time)+'</td><td>'+esc(x.action)+' '+esc(x.type)+'</td><td class="mono">'+esc(x.folder)+' / '+esc(x.path)+'</td><td class="dim">'+esc(x.who)+'</td></tr>').join('')+'</table>':'<div class="empty">No changes since the server started.</div>')+'</div>'}

render();setInterval(()=>{if(tab=='home'&&$('m').style.display!='grid')home()},5000);
</script></body></html>"""


def main(serve=True):
    global LOGO_SVG, LOGIN, APP
    logo = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "logo.svg")).read().strip()
    LOGO_SVG = logo
    LOGIN = LOGIN.replace("__LOGO__", logo)
    APP = APP.replace("__LOGO__", logo)
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), H)
    srv.daemon_threads = True
    cert, key = E.get("DIGONTO_CERT"), E.get("DIGONTO_KEY")
    if cert and key and os.path.exists(cert):                 # HTTPS with the Digonto certificate
        import ssl
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True, do_handshake_on_connect=False)
    print(f"Digonto Sync panel on :{PORT}", flush=True)
    if not serve:
        return srv
    srv.serve_forever()


if __name__ == "__main__":
    main()
