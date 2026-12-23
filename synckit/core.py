"""Digonto Sync - the engine part: joins this computer to the home server's Digonto Sync, runs the sync engine
(Syncthing) in the background and reads its state.  Standard library only; the window is digonto_sync.py.

Same setup as the server's client.sh (`curl http://SERVER/sync | bash`), so computers set up either way are the same:
  engine home  ~/.config/digonto-sync      (Windows %APPDATA%\\Digonto\\Sync, macOS ~/Library/Application Support/Digonto/Sync)
  sync folder  ~/DigontoSync
  engine page  http://127.0.0.1:8384 (only this computer), API key in <home>/apikey
"""
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile

WIN = sys.platform.startswith("win")
MAC = sys.platform == "darwin"
GUI = "127.0.0.1:8384"
FOLDER_ID = "digonto-sync"
SERVER_NAME = "digonto-home"
DEFAULT_SERVERS = ["192.168.2.100", "10.8.0.10"]
NOWIN = 0x08000000 if WIN else 0
IGNORES = ["(?d).DS_Store", "(?d)._*", "(?d)Thumbs.db", "(?d)desktop.ini", ".Trash-*", "(?d).~lock.*#", "~$*"]


class SyncError(Exception):
    pass


# ------------------------------------------------------------------ places
def home():
    if WIN:
        d = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "Digonto", "Sync")
    elif MAC:
        d = os.path.expanduser("~/Library/Application Support/Digonto/Sync")
        old = os.path.expanduser("~/.config/digonto-sync")        # set up by client.sh before
        if os.path.exists(os.path.join(old, "config.xml")) and not os.path.exists(os.path.join(d, "config.xml")):
            d = old
    else:
        d = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "digonto-sync")
    os.makedirs(d, exist_ok=True)
    return d


def p(*a):
    return os.path.join(home(), *a)


def settings():
    try:
        with open(p("digonto-sync.json"), encoding="utf-8") as f:
            s = json.load(f)
    except (OSError, ValueError):
        s = {}
    s.setdefault("server", "")
    s.setdefault("folder", os.path.join(os.path.expanduser("~"), "DigontoSync"))
    return s


def save_settings(s):
    with open(p("digonto-sync.json.tmp"), "w", encoding="utf-8") as f:
        json.dump(s, f, indent=2)
    os.replace(p("digonto-sync.json.tmp"), p("digonto-sync.json"))


def apikey(create=False):
    try:
        k = open(p("apikey")).read().strip()
        if len(k) >= 32:
            return k
    except OSError:
        pass
    if not create:
        return ""
    k = "".join(secrets.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789") for _ in range(32))
    fd = os.open(p("apikey"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(k)
    return k


# ------------------------------------------------------------------ the home server
def parse_join(script):
    """client.sh from the server's Sync panel -> its settings (public device ID and addresses only)"""
    v = {}
    for k in ("SERVER_ID", "SERVER_ADDRS", "SERVER_LAN", "SERVER_VPN"):
        m = re.search(r'^%s="([^"]*)"' % k, script, re.M)
        v[k] = m.group(1) if m else ""
    if not re.fullmatch(r"[A-Z0-9]{7}(-[A-Z0-9]{7}){7}", v["SERVER_ID"]):
        raise SyncError("The server did not send a valid Digonto Sync ID (is Digonto Sync installed on it?)")
    return {"id": v["SERVER_ID"], "addrs": v["SERVER_ADDRS"].split(), "lan": v["SERVER_LAN"], "vpn": v["SERVER_VPN"]}


_SYS_CTX = None


def system_context():
    """an SSL context with the computer's own trusted certificates. The Python inside the Mac app has no
    certificate list of its own ("unable to get local issuer certificate" when downloading the sync engine from
    GitHub), so on a Mac the root certificates come from the macOS keychains. Windows and Linux: Python already
    uses the system's list."""
    global _SYS_CTX
    if _SYS_CTX is not None:
        return _SYS_CTX
    ctx = ssl.create_default_context()
    if MAC:
        pem = ""
        for kc in ("/System/Library/Keychains/SystemRootCertificates.keychain", "/Library/Keychains/System.keychain"):
            try:
                r = subprocess.run(["/usr/bin/security", "find-certificate", "-a", "-p", kc],
                                   capture_output=True, text=True, timeout=20)
                pem += r.stdout
            except (OSError, subprocess.TimeoutExpired):
                pass
        if "BEGIN CERTIFICATE" in pem:
            try:
                ctx.load_verify_locations(cadata=pem)
            except ssl.SSLError:
                # one odd certificate must not spoil the rest: load them one by one
                for block in re.findall(r"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----", pem, re.S):
                    try:
                        ctx.load_verify_locations(cadata=block)
                    except ssl.SSLError:
                        pass
    _SYS_CTX = ctx
    return ctx


def fetch(url, ca=None, timeout=6):
    ctx = None
    if url.startswith("https://"):
        ctx = ssl.create_default_context(cafile=ca) if ca else system_context()
    req = urllib.request.Request(url, headers={"User-Agent": "DigontoSync/1"})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
            return r.read()
    except (ssl.SSLError, urllib.error.URLError) as e:
        # Windows fills its list of root certificates only when Windows itself first needs one, so a fresh PC can
        # miss GitHub's root and Python says "unable to get local issuer certificate". Windows' own downloader
        # fetches the missing root by itself: use it (the engine is still checked with its SHA-256 afterwards).
        reason = getattr(e, "reason", e)
        if WIN and not ca and url.startswith("https://") and isinstance(reason, ssl.SSLError):
            return _fetch_windows(url, timeout)
        raise


def _fetch_windows(url, timeout):
    import tempfile
    fd, tmp = tempfile.mkstemp(prefix="digonto-sync-")
    os.close(fd)
    try:
        q = lambda s: s.replace("'", "''")      # noqa: E731
        ps = (f"$ProgressPreference='SilentlyContinue';[Net.ServicePointManager]::SecurityProtocol='Tls12';"
              f"Invoke-WebRequest -UseBasicParsing -UserAgent 'DigontoSync/1' -Uri '{q(url)}' -OutFile '{q(tmp)}'")
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", ps],
                       check=True, capture_output=True, timeout=max(timeout, 30),
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        with open(tmp, "rb") as f:
            return f.read()
    except (OSError, subprocess.SubprocessError) as e:
        raise SyncError(f"download failed: {e}")
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def join_info(server):
    """talk to the home server: take its certificate authority (plain HTTP, like the browser start page), then the
    Sync settings over HTTPS checked with that CA"""
    hosts = [server] if server else DEFAULT_SERVERS
    last = None
    for h in hosts:
        h = h.strip()
        if not re.fullmatch(r"[A-Za-z0-9.\-]+", h or "-"):
            raise SyncError("Server address: an IP address like 192.168.1.10")
        try:
            ca = b""
            for u in (f"http://{h}/digonto-ca.crt", f"http://{h}:8091/digonto-ca.crt"):   # home server / Sync hub
                try:
                    ca = fetch(u, timeout=4)
                except (OSError, urllib.error.URLError):
                    continue
                if b"BEGIN CERTIFICATE" in ca:
                    break
            if b"BEGIN CERTIFICATE" not in ca:
                raise SyncError("no certificate")
            with open(p("digonto-ca.crt"), "wb") as f:
                f.write(ca)
            j = parse_join(fetch(f"https://{h}:8090/get/client.sh", ca=p("digonto-ca.crt")).decode())
            j["host"] = h
            return j
        except (OSError, urllib.error.URLError, ssl.SSLError, SyncError) as e:
            last = e
    raise SyncError("Could not reach the home server%s.\nAt home: is it on? Away: is Digonto VPN connected?\n(%s)"
                    % (f" at {server}" if server else "", last))


# ------------------------------------------------------------------ the engine (Syncthing)
def engine_dir():
    d = os.path.join(home(), "engine")
    os.makedirs(d, exist_ok=True)
    return d


def engine():
    """path of the syncthing program, or None"""
    own = os.path.join(engine_dir(), "syncthing.exe" if WIN else "syncthing")
    if os.path.exists(own):
        return own
    for c in ("syncthing", "/opt/homebrew/bin/syncthing", "/usr/local/bin/syncthing",
              os.path.expanduser("~/.local/digonto-sync/syncthing")):
        w = shutil.which(c) or (c if os.path.isabs(c) and os.path.exists(c) else None)
        if w:
            return w
    return None


def engine_version():
    e = engine()
    if not e:
        return ""
    try:
        r = subprocess.run([e, "--version"], capture_output=True, text=True, timeout=10, creationflags=NOWIN)
        m = re.search(r"v\d+\.\d+\.\d+", r.stdout)
        return m.group(0) if m else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def download_engine(progress=lambda t: None):
    """Windows / macOS: the official Syncthing release from GitHub, checked against its SHA-256 list.
    (Linux: the .deb already installs the Debian package `syncthing`.)"""
    if not (WIN or MAC):
        raise SyncError("On Linux install it with: sudo apt install syncthing")
    progress("Looking for the newest sync engine …")
    rel = json.loads(fetch("https://api.github.com/repos/syncthing/syncthing/releases/latest", timeout=20))
    import platform                # Windows on ARM: the ARM engine (also when this program runs emulated)
    m = (os.environ.get("PROCESSOR_ARCHITEW6432") or os.environ.get("PROCESSOR_ARCHITECTURE") or platform.machine())
    arch = "arm64" if m.upper() in ("ARM64", "AARCH64") or platform.machine().upper() in ("ARM64", "AARCH64") else "amd64"
    want = "macos-universal" if MAC else f"windows-{arch}"
    zipa = next((a for a in rel["assets"] if want in a["name"] and a["name"].endswith(".zip")), None)
    sums = next((a for a in rel["assets"] if a["name"] == "sha256sum.txt.asc"), None)
    if not zipa or not sums:
        raise SyncError("The sync engine download was not found.")
    lst = fetch(sums["browser_download_url"], timeout=30).decode(errors="replace")
    m = re.search(r"^([0-9a-f]{64})\s+\*?%s$" % re.escape(zipa["name"]), lst, re.M)
    if not m:
        raise SyncError("No checksum for the download - stopped.")
    progress(f"Downloading {zipa['name']} …")
    data = fetch(zipa["browser_download_url"], timeout=300)
    if hashlib.sha256(data).hexdigest() != m.group(1):
        raise SyncError("The download is damaged (checksum differs) - nothing was installed.")
    name = "syncthing.exe" if WIN else "syncthing"
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        member = next((n for n in z.namelist() if n.endswith("/" + name)), None)
        if not member:
            raise SyncError("The download has no engine inside.")
        out = os.path.join(engine_dir(), name)
        with z.open(member) as src, open(out + ".tmp", "wb") as dst:
            shutil.copyfileobj(src, dst)
    os.replace(out + ".tmp", out)
    if not WIN:
        os.chmod(out, 0o755)
        subprocess.run(["xattr", "-d", "com.apple.quarantine", out], capture_output=True)
    progress("Sync engine ready: " + rel.get("tag_name", ""))
    return out


def serve_args(key):
    return ["serve", "--no-browser", f"--home={home()}", f"--gui-address={GUI}", f"--gui-apikey={key}"]


def install_service(key, lan="", vpn="", sid=""):
    """run the engine in the background, also after a restart; plus the home/away check (LAN or VPN address)"""
    e = engine()
    if not e:
        raise SyncError("The sync engine is not installed.")
    if WIN:
        import winreg
        cmd = subprocess.list2cmdline([e] + serve_args(key) + ["--no-console"])
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0,
                            winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, "DigontoSync", 0, winreg.REG_SZ, cmd)
        start_engine(key)
        return
    write_netwatch(key, lan, vpn, sid)
    if MAC:
        la = os.path.expanduser("~/Library/LaunchAgents")
        os.makedirs(la, exist_ok=True)
        logs = os.path.expanduser("~/Library/Logs/digonto-sync.log")
        for label, args, extra in (("dev.digonto.sync", [e] + serve_args(key),
                                    "<key>KeepAlive</key><true/><key>EnvironmentVariables</key><dict><key>STNOUPGRADE</key><string>1</string></dict>"),
                                   ("dev.digonto.sync.netwatch", ["/bin/bash", p("netwatch.sh")],
                                    "<key>StartInterval</key><integer>60</integer>")):
            pl = os.path.join(la, label + ".plist")
            arr = "".join(f"<string>{x}</string>" for x in args)
            with open(pl, "w") as f:
                f.write(f'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
                        f'"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0"><dict><key>Label</key>'
                        f'<string>{label}</string><key>ProgramArguments</key><array>{arr}</array><key>RunAtLoad</key><true/>'
                        f'{extra}<key>StandardOutPath</key><string>{logs}</string><key>StandardErrorPath</key>'
                        f'<string>{logs}</string></dict></plist>\n')
            uid = os.getuid()
            subprocess.run(["launchctl", "bootout", f"gui/{uid}/{label}"], capture_output=True)
            subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", pl], capture_output=True)
        return
    ud = os.path.expanduser("~/.config/systemd/user")
    os.makedirs(ud, exist_ok=True)
    units = {
        "digonto-sync.service": f"[Unit]\nDescription=Digonto Sync (Syncthing engine)\nAfter=network-online.target\n"
                                f"[Service]\nEnvironment=STNOUPGRADE=1\nExecStart={subprocess.list2cmdline([e] + serve_args(key))}\n"
                                f"Restart=on-failure\nRestartSec=5\n[Install]\nWantedBy=default.target\n",
        "digonto-sync-netwatch.service": f"[Unit]\nDescription=Digonto Sync: home LAN or VPN\n[Service]\nType=oneshot\n"
                                         f"ExecStart=/bin/bash {p('netwatch.sh')}\n",
        "digonto-sync-netwatch.timer": "[Unit]\nDescription=Digonto Sync: check home LAN or VPN every minute\n[Timer]\n"
                                       "OnBootSec=30\nOnUnitActiveSec=60\n[Install]\nWantedBy=timers.target\n"}
    for n, t in units.items():
        with open(os.path.join(ud, n), "w") as f:
            f.write(t)
    sc = ["systemctl", "--user"]
    subprocess.run(sc + ["disable", "--now", "syncthing.service"], capture_output=True)
    subprocess.run(sc + ["daemon-reload"], capture_output=True)
    subprocess.run(sc + ["enable", "digonto-sync.service", "digonto-sync-netwatch.timer"], capture_output=True)
    subprocess.run(sc + ["restart", "digonto-sync.service"], capture_output=True)
    subprocess.run(sc + ["start", "digonto-sync-netwatch.timer"], capture_output=True)


def write_netwatch(key, lan, vpn, sid):
    """the same home/away check as client.sh: at home talk to the LAN address, away to the VPN address"""
    if not (lan and vpn and sid):
        return
    head = (f'#!/bin/bash\nSID={sid}\nLAN={lan}\nVPN={vpn}\nKEY=$(cat "{p("apikey")}")\nGUI={GUI}\n'
            f'STATE="{p("netwatch.last")}"\nCA="{p("digonto-ca.crt")}"\n')
    body = r'''api(){ curl -fsS --max-time 10 -H "X-API-Key: $KEY" -H "Content-Type: application/json" -X "$1" "http://$GUI$2" ${3:+-d "$3"}; }
api GET /rest/system/ping >/dev/null 2>&1 || exit 0
if curl -fsS --connect-timeout 2 --max-time 4 --cacert "$CA" "https://$LAN:8090/get/stglobalignore" 2>/dev/null | grep -q "Digonto Sync"; then
  WANT=$LAN; WHERE=home
else
  WANT=$VPN; WHERE=away
fi
if [ "$(cat "$STATE" 2>/dev/null)" != "$WANT" ]; then
  api PATCH "/rest/config/devices/$SID" "{\"addresses\":[\"tcp://$WANT:22000\"]}" >/dev/null && echo "$WANT" > "$STATE"
  echo "$(date '+%F %T') $WHERE -> server address $WANT"
fi
if [ "$WHERE" = home ] && api GET /rest/system/connections 2>/dev/null | tr -d ' \n' | grep -q "\"address\":\"$VPN:"; then
  api PATCH "/rest/config/devices/$SID" '{"paused":true}' >/dev/null; sleep 2
  api PATCH "/rest/config/devices/$SID" '{"paused":false}' >/dev/null
fi
exit 0
'''
    with open(p("netwatch.sh"), "w") as f:
        f.write(head + body)
    os.chmod(p("netwatch.sh"), 0o700)
    try:
        os.remove(p("netwatch.last"))
    except OSError:
        pass


def start_engine(key):
    """start it now (Windows, or when the service is not running)"""
    e = engine()
    if not e:
        raise SyncError("The sync engine is not installed.")
    env = dict(os.environ, STNOUPGRADE="1")
    flags = (0x00000008 | NOWIN) if WIN else 0                  # DETACHED_PROCESS
    subprocess.Popen([e] + serve_args(key) + (["--no-console"] if WIN else []), env=env, creationflags=flags,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=not WIN)


def remove_service():
    """stop the engine and the background parts. The sync folder and its files stay."""
    try:
        api("POST", "/rest/system/shutdown")
    except SyncError:
        pass
    if WIN:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0,
                                winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, "DigontoSync")
        except OSError:
            pass
    elif MAC:
        for label in ("dev.digonto.sync", "dev.digonto.sync.netwatch"):
            subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{label}"], capture_output=True)
            try:
                os.remove(os.path.expanduser(f"~/Library/LaunchAgents/{label}.plist"))
            except OSError:
                pass
    else:
        subprocess.run(["systemctl", "--user", "disable", "--now", "digonto-sync.service", "digonto-sync-netwatch.timer"],
                       capture_output=True)
    s = settings()
    s["joined"] = False
    save_settings(s)


# ------------------------------------------------------------------ engine API
def api(method, path, body=None, timeout=8, headers=False):
    key = apikey()
    if not key:
        raise SyncError("not set up")
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"http://{GUI}{path}", data=data, method=method,
                                 headers={"X-API-Key": key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            if headers:
                return dict(r.headers)
            return json.loads(raw) if raw[:1] in (b"{", b"[") else raw.decode(errors="replace")
    except urllib.error.HTTPError as e:
        raise SyncError(f"engine: {e.code} {e.read()[:200].decode(errors='replace')}")
    except (OSError, ValueError) as e:
        raise SyncError(f"engine not running ({e})")


def running():
    try:
        api("GET", "/rest/system/ping", timeout=2)
        return True
    except SyncError:
        return False


def wait_running(sec=60):
    for _ in range(sec):
        if running():
            return True
        time.sleep(1)
    return False


def my_id():
    return api("GET", "/rest/system/ping", headers=True).get("X-Syncthing-Id", "")


def configure(j, folder):
    """the same settings as client.sh: private mode, the home server, the DigontoSync folder"""
    api("PATCH", "/rest/config/options", {"globalAnnounceEnabled": False, "relaysEnabled": False, "natEnabled": False,
                                          "localAnnounceEnabled": True, "urAccepted": -1, "crashReportingEnabled": False,
                                          "autoUpgradeIntervalH": 0, "startBrowser": False})
    try:
        api("DELETE", "/rest/config/folders/default")
    except SyncError:
        pass
    me = my_id()
    name = socket.gethostname().split(".")[0]
    try:
        api("PATCH", f"/rest/config/devices/{me}", {"name": name})
    except SyncError:
        pass
    addrs = [f"tcp://{j['lan']}:22000"] + ([f"tcp://{j['vpn']}:22000"] if WIN and j.get("vpn") else []) + ["dynamic"]
    for d in api("GET", "/rest/config/devices"):
        if d.get("name") == SERVER_NAME and d["deviceID"] != j["id"]:         # old hub before a reinstall
            api("DELETE", f"/rest/config/devices/{d['deviceID']}")
    api("PUT", f"/rest/config/devices/{j['id']}", {"deviceID": j["id"], "name": SERVER_NAME, "addresses": addrs,
                                                     "autoAcceptFolders": True, "compression": "metadata"})
    os.makedirs(folder, exist_ok=True)
    f = {"id": FOLDER_ID, "label": "DigontoSync", "path": folder, "type": "sendreceive", "fsWatcherEnabled": True,
         "rescanIntervalS": 3600, "devices": [{"deviceID": j["id"]}, {"deviceID": me}]}
    api("PUT", f"/rest/config/folders/{FOLDER_ID}", f)
    try:
        api("POST", f"/rest/db/ignores?folder={FOLDER_ID}", {"ignore": IGNORES})
    except SyncError:
        pass
    return me, name


def join(server, folder, progress=lambda t: None):
    """the whole setup; returns this computer's device ID"""
    progress("Talking to your home server …")
    j = join_info(server)
    if not engine():
        if WIN or MAC:
            download_engine(progress)
        else:
            raise SyncError("The sync engine is missing: sudo apt install syncthing")
    progress("Starting the sync engine …")
    key = apikey(create=True)
    install_service(key, j["lan"], j["vpn"], j["id"])
    if not wait_running(60):
        start_engine(key)
        if not wait_running(30):
            raise SyncError("The sync engine did not start.")
    progress("Connecting the DigontoSync folder …")
    me, name = configure(j, folder)
    s = settings()
    s.update(server=j["host"], folder=folder, server_id=j["id"], lan=j["lan"], vpn=j["vpn"], joined=True, name=name)
    save_settings(s)
    return me


# ------------------------------------------------------------------ what the window shows
def status():
    s = settings()
    out = {"joined": bool(s.get("joined")), "running": False, "server": s.get("server", ""), "folder": s.get("folder")}
    if not out["joined"]:
        return out
    try:
        out["me"] = my_id()
        out["running"] = True
    except SyncError:
        return out
    sid = s.get("server_id", "")
    try:
        con = api("GET", "/rest/system/connections").get("connections", {}).get(sid, {})
    except SyncError:
        con = {}
    out["connected"] = bool(con.get("connected"))
    out["paused"] = bool(con.get("paused"))
    out["address"] = con.get("address", "")
    try:
        st = api("GET", f"/rest/db/status?folder={FOLDER_ID}")
    except SyncError:
        st = {}
    out["state"] = st.get("state", "")                          # idle, scanning, syncing, error, …
    out["files"] = st.get("localFiles", 0)
    out["bytes"] = st.get("localBytes", 0)
    out["need"] = st.get("needBytes", 0)
    out["need_files"] = st.get("needFiles", 0)
    total = st.get("globalBytes", 0)
    out["pct"] = 100 if not total else int(100 * (total - st.get("needBytes", 0)) / total)
    try:
        comp = api("GET", f"/rest/db/completion?device={sid}&folder={FOLDER_ID}")
        out["server_pct"] = int(comp.get("completion", 100))
    except SyncError:
        out["server_pct"] = None
    try:
        out["errors"] = len(api("GET", f"/rest/folder/errors?folder={FOLDER_ID}").get("errors") or [])
    except SyncError:
        out["errors"] = 0
    return out


def recent(limit=15):
    """the last changed files: [(time, 'added'|'changed'|'deleted', path, 'here'|'from server')]"""
    try:
        ev = api("GET", "/rest/events/disk?since=0&limit=60&timeout=0")
    except SyncError:
        return []
    out = []
    for e in reversed(ev or []):
        d = e.get("data") or {}
        if d.get("folder") != FOLDER_ID:
            continue
        out.append((e.get("time", "")[:19].replace("T", " "), {"modified": "changed"}.get(d.get("action"), d.get("action", "")),
                    d.get("path", ""), "here" if e.get("type") == "LocalChangeDetected" else "from the server"))
        if len(out) >= limit:
            break
    return out


def pause(on):
    s = settings()
    api("PATCH", f"/rest/config/devices/{s['server_id']}", {"paused": bool(on)})


def rescan():
    api("POST", f"/rest/db/scan?folder={FOLDER_ID}")


def panel_url():
    s = settings()
    return f"https://{s.get('server') or DEFAULT_SERVERS[0]}:8090"
