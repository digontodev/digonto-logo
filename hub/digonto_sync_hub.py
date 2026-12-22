#!/usr/bin/env python3
"""Digonto Sync hub - your own sync server, on Linux, Windows or macOS.

One program does everything:
  * runs the sync engine (Syncthing) in private mode: no public discovery, no relays, only your network / VPN;
  * makes its own small certificate authority (CA) and an HTTPS certificate for this computer;
  * serves the panel on https://<this computer>:8090 (approve devices, conflicts, old versions, activity);
  * serves the CA and the Linux/Mac setup script on http://<this computer>:8091 (that is how devices join);
  * first start: the admin account is made in the browser with the setup code (shown by the installer and kept in
    setup-code.txt in the hub's folder).

    digonto-sync-hub              run the hub (the installers start it for you, also after a restart)
    digonto-sync-hub --info       print the folder, the addresses and the setup code
Python standard library + `cryptography` (for the certificates; `openssl` is used when it is missing).
"""
import ipaddress
import json
import re
import os
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSION = "2.2.1"
PANEL_PORT = 8090
PLAIN_PORT = 8091
ENGINE_GUI = "127.0.0.1:8389"          # not 8384: a Digonto Sync app on the same computer uses that one
WIN = sys.platform == "win32"
MAC = sys.platform == "darwin"
HERE = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
RES = getattr(sys, "_MEIPASS", HERE)


def home():
    if os.environ.get("DIGONTO_HUB_HOME"):
        return os.environ["DIGONTO_HUB_HOME"]
    if WIN:
        return os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Digonto Sync Hub")
    if MAC:
        return os.path.expanduser("~/Library/Application Support/Digonto Sync Hub")
    return "/var/lib/digonto-sync-hub" if os.geteuid() == 0 else os.path.expanduser("~/.local/share/digonto-sync-hub")


H = home()


def p(*a):
    return os.path.join(H, *a)


def log(msg):
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
    try:
        print(line, flush=True)
    except (OSError, AttributeError, ValueError):     # Windows without a console window
        pass
    try:
        with open(p("hub.log"), "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


# ------------------------------------------------------------------ settings
def load():
    try:
        with open(p("hub.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save(cfg):
    os.makedirs(H, exist_ok=True)
    tmp = p("hub.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
    os.replace(tmp, p("hub.json"))
    if not WIN:
        os.chmod(p("hub.json"), 0o600)


def first_settings():
    cfg = load()
    changed = False
    if not cfg.get("apikey"):
        cfg["apikey"] = secrets.token_urlsafe(32)
        changed = True
    if not cfg.get("folder"):
        root = "/srv/digonto-sync" if (not WIN and not MAC and os.geteuid() == 0) else os.path.expanduser("~")
        cfg["folder"] = os.path.join(root, "DigontoSync")
        changed = True
    if not cfg.get("camera"):
        cfg["camera"] = os.path.join(os.path.dirname(cfg["folder"]), "DigontoSync PhoneCamera")
        changed = True
    if not cfg.get("hash") and not cfg.get("setup_code"):
        cfg["setup_code"] = "-".join(secrets.token_hex(2).upper() for _ in range(3))
        changed = True
    if changed:
        save(cfg)
    if cfg.get("setup_code") and not cfg.get("hash"):
        with open(p("setup-code.txt"), "w") as f:
            f.write(cfg["setup_code"] + "\n")
    return cfg


def lan_ips():
    """this computer's addresses in private networks (home LAN, VPN)"""
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 9))          # no packet is sent; it only picks the outgoing interface
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(a[4][0])
    except OSError:
        pass
    out = [i for i in ips if ipaddress.ip_address(i).is_private and not i.startswith("127.")]
    return sorted(out)


# ------------------------------------------------------------------ certificates
def certificates():
    """own CA (kept) + a certificate for this computer's names and addresses (made again when an address changes)"""
    ca_crt, ca_key, crt, key = p("digonto-ca.crt"), p("ca.key"), p("hub.crt"), p("hub.key")
    names = sorted(set(lan_ips() + ["127.0.0.1"]))
    stamp = p("hub.names")
    try:
        old = open(stamp).read().split()
    except OSError:
        old = []
    if os.path.exists(crt) and os.path.exists(ca_crt) and old == names:
        return crt, key
    try:
        _certs_cryptography(ca_crt, ca_key, crt, key, names)
    except ImportError:
        _certs_openssl(ca_crt, ca_key, crt, key, names)
    with open(stamp, "w") as f:
        f.write("\n".join(names))
    log("certificate for: " + ", ".join(names))
    return crt, key


def _certs_cryptography(ca_crt, ca_key, crt, key, names):
    import datetime
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    now = datetime.datetime.now(datetime.timezone.utc)
    pem = serialization.Encoding.PEM
    if os.path.exists(ca_crt) and os.path.exists(ca_key):
        ca = x509.load_pem_x509_certificate(open(ca_crt, "rb").read())
        cak = serialization.load_pem_private_key(open(ca_key, "rb").read(), None)
    else:
        cak = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"Digonto Sync hub CA ({socket.gethostname()})")])
        ca = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(cak.public_key())
              .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
              .not_valid_after(now + datetime.timedelta(days=3650))
              .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
              .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
              .add_extension(x509.SubjectKeyIdentifier.from_public_key(cak.public_key()), critical=False)
              .sign(cak, hashes.SHA256()))
        _write(ca_key, cak.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()), 0o600)
        _write(ca_crt, ca.public_bytes(pem), 0o644)
    k = ec.generate_private_key(ec.SECP256R1())
    san = [x509.DNSName(socket.gethostname()), x509.DNSName("localhost")] + \
          [x509.IPAddress(ipaddress.ip_address(n)) for n in names]
    c = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Digonto Sync hub")]))
         .issuer_name(ca.subject).public_key(k.public_key()).serial_number(x509.random_serial_number())
         .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=820))
         .add_extension(x509.SubjectAlternativeName(san), critical=False)
         .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
         .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
         .add_extension(x509.KeyUsage(True, False, False, False, False, False, False, False, False), critical=True)
         .add_extension(x509.SubjectKeyIdentifier.from_public_key(k.public_key()), critical=False)
         .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(cak.public_key()), critical=False)
         .sign(cak, hashes.SHA256()))
    _write(key, k.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()), 0o600)
    _write(crt, c.public_bytes(pem), 0o644)


def _certs_openssl(ca_crt, ca_key, crt, key, names):
    o = shutil.which("openssl")
    if not o:
        raise SystemExit("Neither the Python 'cryptography' package nor 'openssl' is there - cannot make certificates.")
    if not (os.path.exists(ca_crt) and os.path.exists(ca_key)):
        subprocess.run([o, "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
                        "-keyout", ca_key, "-out", ca_crt, "-days", "3650", "-subj", "/CN=Digonto Sync hub CA",
                        "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0",
                        "-addext", "keyUsage=critical,keyCertSign,cRLSign",
                        "-addext", "subjectKeyIdentifier=hash"], check=True, capture_output=True)
    csr = p("hub.csr")
    ext = p("hub.ext")
    with open(ext, "w") as f:
        f.write("subjectAltName=" + ",".join([f"DNS:{socket.gethostname()}", "DNS:localhost"] +
                                             [f"IP:{n}" for n in names]) + "\nextendedKeyUsage=serverAuth\n"
                "keyUsage=critical,digitalSignature\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid\n")
    subprocess.run([o, "req", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-keyout", key,
                    "-out", csr, "-subj", "/CN=Digonto Sync hub"], check=True, capture_output=True)
    subprocess.run([o, "x509", "-req", "-in", csr, "-CA", ca_crt, "-CAkey", ca_key, "-CAcreateserial", "-out", crt,
                    "-days", "820", "-extfile", ext], check=True, capture_output=True)
    for f in (csr, ext):
        os.remove(f)


def _write(path, data, mode):
    with open(path, "wb") as f:
        f.write(data)
    if not WIN:
        os.chmod(path, mode)


# ------------------------------------------------------------------ the engine
def engine_bin():
    exe = "syncthing.exe" if WIN else "syncthing"
    for c in (os.path.join(HERE, "engine", exe), os.path.join(H, "engine", exe), os.path.join(HERE, exe)):
        if os.path.isfile(c):
            return c
    return shutil.which("syncthing")


class Engine:
    def __init__(self, cfg):
        self.cfg, self.proc, self.stop = cfg, None, False

    def start(self):
        threading.Thread(target=self._keep, daemon=True).start()

    def _keep(self):
        b = engine_bin()
        if not b:
            log("the sync engine (Syncthing) is missing - run the installer again")
            return
        env = dict(os.environ, STNOUPGRADE="1", STNODEFAULTFOLDER="1")
        data = p("engine-data")
        if not os.path.exists(os.path.join(data, "config.xml")):
            # make the settings before the first start, so the engine never talks to the public servers
            subprocess.run([b, "generate", f"--home={data}"], capture_output=True, env=env,
                           creationflags=0x08000000 if WIN else 0)
            cx = os.path.join(data, "config.xml")
            try:
                with open(cx, encoding="utf-8") as f:
                    x = f.read()
                for k, v in (("globalAnnounceEnabled", "false"), ("relaysEnabled", "false"), ("natEnabled", "false"),
                             ("urAccepted", "-1"), ("crashReportingEnabled", "false"), ("startBrowser", "false"),
                             ("autoUpgradeIntervalH", "0")):
                    x = re.sub(rf"<{k}>[^<]*</{k}>", f"<{k}>{v}</{k}>", x)
                with open(cx, "w", encoding="utf-8") as f:
                    f.write(x)
            except OSError:
                pass
        while not self.stop:
            args = [b, "serve", "--no-browser", "--no-restart", f"--home={p('engine-data')}",
                    f"--gui-address={ENGINE_GUI}", f"--gui-apikey={self.cfg['apikey']}"]
            flags = 0x08000000 if WIN else 0        # CREATE_NO_WINDOW: no black window on Windows
            with open(p("engine.log"), "ab") as lf:
                self.proc = subprocess.Popen(args, stdout=lf, stderr=subprocess.STDOUT, env=env, creationflags=flags)
                self.proc.wait()
            if not self.stop:
                log(f"sync engine stopped ({self.proc.returncode}) - starting it again")
                time.sleep(5)

    def api(self, method, path, body=None, timeout=15):
        req = urllib.request.Request(f"http://{ENGINE_GUI}{path}", method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"X-API-Key": self.cfg["apikey"], "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
        return json.loads(raw) if raw[:1] in (b"{", b"[") else raw

    def wait(self, sec=90):
        for _ in range(sec):
            try:
                self.api("GET", "/rest/system/ping", timeout=3)
                return True
            except (OSError, urllib.error.URLError):
                time.sleep(1)
        return False

    def configure(self):
        """private mode, the one shared folder, 30 days of old versions (same as the Digonto home server)"""
        my = self.api("GET", "/rest/system/status")["myID"]
        self.api("PATCH", "/rest/config/options", {
            "globalAnnounceEnabled": False, "relaysEnabled": False, "natEnabled": False, "localAnnounceEnabled": True,
            "urAccepted": -1, "crashReportingEnabled": False, "autoUpgradeIntervalH": 0, "startBrowser": False,
            "listenAddresses": ["tcp://0.0.0.0:22000", "quic://0.0.0.0:22000"]})
        self.api("PATCH", f"/rest/config/devices/{my}", {"name": "digonto-home"})
        try:
            self.api("DELETE", "/rest/config/folders/default")
        except urllib.error.HTTPError:
            pass
        folder = self.cfg["folder"]
        os.makedirs(folder, exist_ok=True)
        os.makedirs(self.cfg["camera"], exist_ok=True)
        try:
            self.api("GET", "/rest/config/folders/digonto-sync")
            self.api("PATCH", "/rest/config/folders/digonto-sync", {"path": folder, "label": "DigontoSync"})
        except urllib.error.HTTPError:
            self.api("POST", "/rest/config/folders", {"id": "digonto-sync", "label": "DigontoSync", "path": folder,
                                                       "type": "sendreceive", "fsWatcherEnabled": True,
                                                       "rescanIntervalS": 3600, "devices": [{"deviceID": my}]})
        self.api("PATCH", "/rest/config/folders/digonto-sync", {"versioning": {
            "type": "staggered", "params": {"maxAge": "2592000", "cleanInterval": "3600"}, "cleanupIntervalS": 3600}})
        ign = os.path.join(folder, ".stglobalignore")
        if not os.path.exists(ign):
            with open(ign, "w") as f:
                f.write("// Digonto Sync - shared ignore rules for every device (edit here, it syncs everywhere)\n"
                        "(?d).DS_Store\n(?d)._*\n(?d)Thumbs.db\n(?d)desktop.ini\n.Trash-*\n(?d).~lock.*#\n~$*\n")
        self.api("POST", "/rest/db/ignores?folder=digonto-sync", {"ignore": ["#include .stglobalignore"]})
        return my


# ------------------------------------------------------------------ plain HTTP: the CA and the setup script
START = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Digonto Sync hub</title><style>body{margin:0;background:#141019;color:#efe8f2;font:15px system-ui,sans-serif;display:grid;place-items:center;min-height:100vh}
main{max-width:560px;padding:30px}a.b{display:inline-block;margin:6px 8px 6px 0;padding:10px 16px;border-radius:10px;background:#211a29;border:1px solid #33283d;color:#ffb35c;text-decoration:none}
code{background:#211a29;padding:2px 6px;border-radius:6px}p{color:#a394ad}</style></head><body><main>
<h1>Digonto Sync hub</h1><p>This computer keeps your <b>DigontoSync</b> folder in sync on all your devices – only in your own network.</p>
<a class="b" href="https://__HOST__:8090/">Open the panel</a><a class="b" href="/digonto-ca.crt" download>Download the hub's certificate (CA)</a>
<p>Devices: install the <b>Digonto Sync</b> app (Windows, Mac, Linux, Android) and type <code>__HOST__</code>.<br>
Linux / Mac in a Terminal: <code>curl -fsSL http://__HOST__:8091/sync | bash</code></p></main></body></html>"""

BOOT = """#!/bin/bash
# Digonto Sync: trust this hub's certificate, then run its setup script over HTTPS
set -e
d="$HOME/.config/digonto-sync"; mkdir -p "$d"
curl -fsS "http://__HOST__:8091/digonto-ca.crt" -o "$d/digonto-ca.crt"
curl -fsSL --cacert "$d/digonto-ca.crt" "https://__HOST__:8090/get/client.sh" | bash
"""


class Plain(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
        if not host.replace(".", "").replace("-", "").isalnum():
            host = (lan_ips() or ["127.0.0.1"])[0]
        path = self.path.split("?")[0]
        if path == "/digonto-ca.crt":
            body, ctype = open(p("digonto-ca.crt"), "rb").read(), "application/x-x509-ca-cert"
        elif path == "/sync":
            body, ctype = BOOT.replace("__HOST__", host).encode(), "text/plain; charset=utf-8"
        elif path == "/":
            body, ctype = START.replace("__HOST__", host).encode(), "text/html; charset=utf-8"
        else:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


# ------------------------------------------------------------------ run
def info(cfg):
    if sys.stdout is None:                               # Windows without a console window
        return
    ips = lan_ips()
    print(f"Digonto Sync hub {VERSION}")
    print(f"  hub folder:   {H}")
    print(f"  synced folder: {cfg['folder']}")
    for ip in ips or ["<this computer's address>"]:
        print(f"  panel:        https://{ip}:{PANEL_PORT}   devices join with: {ip}")
    if cfg.get("setup_code") and not cfg.get("hash"):
        print(f"  setup code:   {cfg['setup_code']}   (make the admin account in the panel)")


def main():
    os.makedirs(H, exist_ok=True)
    cfg = first_settings()
    if "--info" in sys.argv:
        info(cfg)
        return
    if "--version" in sys.argv:
        print(VERSION)
        return
    log(f"Digonto Sync hub {VERSION} starting in {H}")
    crt, key = certificates()
    eng = Engine(cfg)
    eng.start()
    if eng.wait():
        try:
            log("engine ID: " + eng.configure())
        except Exception as e:                              # noqa: BLE001
            log(f"could not set up the engine: {e}")
    else:
        log("the sync engine did not start - see engine.log")
    ips = lan_ips()
    os.environ.update(SYNC_USER=cfg.get("user", "admin"), SYNC_HASH=cfg.get("hash", ""),
                      ST_URL=f"http://{ENGINE_GUI}", ST_APIKEY=cfg["apikey"], SYNC_DIR=cfg["folder"],
                      CAMERA_DIR=cfg["camera"], SYNC_PORT=str(PANEL_PORT), LAN_IP=ips[0] if ips else "",
                      VPN_IP=next((i for i in ips if i.startswith("10.")), ""), SETUP_CODE=cfg.get("setup_code", ""),
                      DIGONTO_CERT=crt, DIGONTO_KEY=key)
    sys.path.insert(0, RES)
    import hubpanel

    def on_setup(user, h):
        c = load()
        c.update(user=user, hash=h)
        c.pop("setup_code", None)
        save(c)
        try:
            os.remove(p("setup-code.txt"))
        except OSError:
            pass
        log(f"admin account '{user}' made")
    hubpanel.ON_SETUP = on_setup
    panel = hubpanel.main(serve=False)
    plain = ThreadingHTTPServer(("0.0.0.0", PLAIN_PORT), Plain)
    plain.daemon_threads = True
    threading.Thread(target=plain.serve_forever, daemon=True).start()
    info(cfg)
    try:
        panel.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        eng.stop = True
        if eng.proc:
            eng.proc.terminate()


if __name__ == "__main__":
    main()
