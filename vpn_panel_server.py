import base64
import io
import zipfile
import hashlib
import json
import os
import re
import socket
import subprocess
import shutil
from urllib.parse import parse_qs, urlparse
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HTML = ROOT / "vpn_panel.html"
EXTRA = ROOT / "panel_extra.js"
PANEL_USER = os.environ.get("PANEL_USER", "admin")
PANEL_PASSWORD = os.environ.get("PANEL_PASSWORD", "")
ROUTER_HOST = os.environ.get("ROUTER_HOST", "10.77.0.1")
ROUTER_PORT = int(os.environ.get("ROUTER_API_PORT", "8728"))
ROUTER_USER = os.environ.get("ROUTER_USER", "admin")
ROUTER_PASSWORD = os.environ.get("ROUTER_PASSWORD", "")
SSH_KEY = os.environ.get("PANEL_SSH_KEY", "")
LOCAL_SERVER = os.environ.get("PANEL_LOCAL_SERVER", "0") == "1"
SERVER_HOST = os.environ.get("PANEL_SERVER_HOST", "127.0.0.1")
SERVER_PORT = os.environ.get("PANEL_SERVER_PORT", "4466")
DOMAIN = os.environ.get("VPN_DOMAIN", "vpn.example.com")
PANEL_PORT = int(os.environ.get("PANEL_PORT", "1111"))
PANEL_BIND = os.environ.get("PANEL_BIND", "0.0.0.0")

def enc_len(n):
    if n < 0x80: return bytes([n])
    if n < 0x4000: return bytes([(n >> 8) | 0x80, n & 255])
    if n < 0x200000: return bytes([(n >> 16) | 0xc0, (n >> 8) & 255, n & 255])
    if n < 0x10000000: return bytes([(n >> 24) | 0xe0, (n >> 16) & 255, (n >> 8) & 255, n & 255])
    return b"\xf0" + n.to_bytes(4, "big")

def api_word(value):
    value = value.encode() if isinstance(value, str) else value
    return enc_len(len(value)) + value

def api_sentence(words):
    return b"".join(api_word(w) for w in words) + b"\0"

def read_word(sock):
    first = sock.recv(1)
    if not first: raise ConnectionError("RouterOS API closed")
    b = first[0]
    if b < 0x80: length = b
    elif b < 0xc0: length = ((b & 0x3f) << 8) | sock.recv(1)[0]
    elif b < 0xe0: length = ((b & 0x1f) << 16) | int.from_bytes(sock.recv(2), "big")
    elif b < 0xf0: length = ((b & 0x0f) << 24) | int.from_bytes(sock.recv(3), "big")
    else: length = int.from_bytes(sock.recv(4), "big")
    return sock.recv(length) if length else b""

def read_sentence(sock):
    result = []
    while True:
        word = read_word(sock)
        if not word: return result
        result.append(word.decode(errors="replace"))

def api_call(words):
    with socket.create_connection((ROUTER_HOST, ROUTER_PORT), 3) as sock:
        # The router tunnel can be temporarily unavailable.  Every read must
        # have a deadline so one dead API connection cannot freeze the panel.
        sock.settimeout(3)
        rows = send_api(sock, ["/login", f"=name={ROUTER_USER}", f"=password={ROUTER_PASSWORD}"])
        if rows and any(w.startswith("=ret=") for w in rows[0]):
            ret = next(w[5:] for w in rows[0] if w.startswith("=ret="))
            response = "00" + hashlib.md5(bytes.fromhex("00") + ROUTER_PASSWORD.encode() + bytes.fromhex(ret)).hexdigest()
            send_api(sock, ["/login", f"=name={ROUTER_USER}", f"=response={response}"])
        return send_api(sock, words)

def send_api(sock, words):
    sock.sendall(api_sentence(words))
    rows = []
    while True:
        row = read_sentence(sock)
        rows.append(row)
        if row and row[0] in ("!done", "!trap", "!fatal"): return rows

def rows_to_dicts(rows):
    result = []
    for row in rows:
        if not row or row[0] != "!re": continue
        item = {}
        for part in row[1:]:
            if part.startswith("=") and "=" in part[1:]:
                key, value = part[1:].split("=", 1)
                item[key] = value
        result.append(item)
    return result

TUNNEL_TYPES = {
    "ovpn-codex": "ovpn-client",
    "l2tp-codex": "l2tp-client",
    "sstp-codex": "sstp-client",
}


def router_state():
    if not ROUTER_PASSWORD:
        return {"domain": DOMAIN, "ovpn": [], "l2tp": [], "sstp": [], "routes": [], "nat": [], "stats": [], "addresses": [], "interfaces": [], "wireless": [], "arp": []}
    jobs = [
        ("ovpn", ["/interface/ovpn-client/print", "=.proplist=name,connect-to,port,running,disabled"]),
        ("l2tp", ["/interface/l2tp-client/print", "=.proplist=name,connect-to,running,disabled"]),
        ("sstp", ["/interface/sstp-client/print", "=.proplist=name,connect-to,running,disabled"]),
        ("routes", ["/ip/route/print", "detail=yes"]),
        ("nat", ["/ip/firewall/nat/print", "detail=yes"]),
        ("addresses", ["/ip/address/print", "detail=yes"]),
        ("interfaces", ["/interface/print", "detail=yes"]),
        ("wireless", ["/interface/wireless/registration-table/print", "detail=yes"]),
        ("arp", ["/ip/arp/print", "detail=yes"]),
    ]
    def fetch(job):
        for _ in range(2):
            try: return rows_to_dicts(api_call(job[1]))
            except Exception: pass
        return []
    with ThreadPoolExecutor(max_workers=8) as pool:
        values = list(pool.map(fetch, jobs))
    ovpn, l2tp, sstp, routes, nat, addresses, interfaces, wireless, arp = values
    stats = [{"name": x.get("out-interface", ""), "rx-byte": x.get("bytes", "0"), "tx-byte": "0", "packets": x.get("packets", "0")} for x in nat if x.get("out-interface") in TUNNEL_TYPES]
    interfaces = [x for x in interfaces if x.get("name") in TUNNEL_TYPES]
    addresses = [x for x in addresses if x.get("interface") in TUNNEL_TYPES]
    return {"domain": DOMAIN, "ovpn": ovpn, "l2tp": l2tp, "sstp": sstp, "routes": routes, "nat": nat, "stats": stats, "addresses": addresses, "interfaces": interfaces, "wireless": wireless, "arp": arp}


def toggle_tunnel(name, enabled):
    if name not in TUNNEL_TYPES or not isinstance(enabled, bool):
        raise ValueError("تونل یا وضعیت نامعتبر است")
    path = "/interface/" + TUNNEL_TYPES[name]
    rows = rows_to_dicts(api_call([path + "/print", "?name=" + name, "=.proplist=.id,name"]))
    if len(rows) != 1:
        raise ValueError("تونل روی میکروتیک پیدا نشد")
    result = api_call([path + "/set", "=.id=" + rows[0][".id"], "=disabled=" + ("no" if enabled else "yes")])
    if any(row[0] in {"!trap", "!fatal"} for row in result):
        raise RuntimeError("میکروتیک تغییر وضعیت تونل را نپذیرفت")
    return {"ok": True, "name": name, "enabled": enabled}

def safe_ssh(command):
    if LOCAL_SERVER:
        return subprocess.run(["bash", "-lc", command], capture_output=True, text=True, timeout=12)
    if not SSH_KEY: raise RuntimeError("PANEL_SSH_KEY is not configured")
    return subprocess.run(["ssh", "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=5", "-i", SSH_KEY, "-p", str(SERVER_PORT), f"root@{SERVER_HOST}", command], capture_output=True, text=True, timeout=12)

def server_state():
    services = "openvpn-server@codex6 openvpn-server@codexudp strongswan-starter xl2tpd"
    if os.environ.get("SSTP_PORT") or (LOCAL_SERVER and Path("/etc/systemd/system/codex-sstp.service").exists()):
        services += " codex-sstp"
    result = safe_ssh("systemctl is-active " + services)
    states = result.stdout.splitlines()
    metrics = safe_ssh("uptime -p; free -m | awk 'NR==2{print $3\"/\"$2}' ; df -P / | awk 'NR==2{print $5}'")
    lines = metrics.stdout.splitlines()
    service_output = "\n".join(f"{name}: {state}" for name, state in zip(services.split(), states))
    return {"ok": len(states) == len(services.split()) and all(state == "active" for state in states),
            "output": service_output or result.stderr, "domain": DOMAIN,
            "uptime": lines[0] if len(lines) > 0 else "—", "memory": lines[1] if len(lines) > 1 else "—",
            "disk": lines[2] if len(lines) > 2 else "—"}

def users_state():
    if ROUTER_PASSWORD:
        try:
            router = rows_to_dicts(api_call(["/user/print", "detail=yes"]))
        except Exception:
            router = []
    else:
        router = []
    l2tp = []
    try:
        with open("/etc/ppp/chap-secrets", "r", encoding="utf-8") as f:
            for line in f:
                raw=line.strip(); disabled=raw.startswith("#"); parts=raw.lstrip("# ").split()
                if len(parts) == 4 and parts[1] in {"*", "codex-l2tp"}:
                    l2tp.append({"username": parts[0], "protocol": "L2TP/IPsec", "disabled": disabled})
    except OSError:
        pass
    ovpn = []
    try:
        with open("/etc/openvpn/codex6-users", "r", encoding="utf-8") as f:
            for name in f.read().splitlines():
                if name.strip() and name.strip() not in {x["username"] for x in ovpn}:
                    locked=subprocess.run(["passwd","-S",name.strip()],capture_output=True,text=True).stdout.split()
                    ovpn.append({"username": name.strip(), "protocol": "OpenVPN/PAM", "disabled": len(locked)>1 and locked[1] in {"L","LK"}})
    except OSError:
        pass
    if ROUTER_PASSWORD:
        try:
            active = rows_to_dicts(api_call(["/ppp/active/print", "detail=yes"]))
            leases = rows_to_dicts(api_call(["/ip/dhcp-server/lease/print", "detail=yes"]))
        except Exception:
            active, leases = [], []
    else:
        active, leases = [], []
    return {"router": router, "l2tp": l2tp, "openvpn": ovpn, "active": active, "leases": leases}

def managed_openvpn_users():
    path = Path("/etc/openvpn/codex6-users")
    return set(path.read_text(encoding="utf-8").splitlines()) if path.exists() else set()


def create_vpn_user(protocol, username, password):
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,32}", username): raise ValueError("نام کاربری نامعتبر است")
    if not isinstance(password, str) or not 1 <= len(password) <= 128 or any(c in password for c in "\r\n"):
        raise ValueError("رمز نباید خالی یا دارای خط جدید باشد")
    if protocol == "failover":
        # One identity, two server-side credentials: TCP OpenVPN + UDP L2TP.
        if not re.fullmatch(r"[A-Za-z0-9._@%+=:!-]+", password):
            raise ValueError("رمز L2TP شامل نویسهٔ پشتیبانی‌نشده است")
        create_vpn_user("openvpn", username, password)
        create_vpn_user("l2tp", username, password)
        return {"ok": True, "protocol": "failover", "username": username}
    if protocol == "l2tp":
        if not re.fullmatch(r"[A-Za-z0-9._@%+=:!-]+", password):
            raise ValueError("رمز L2TP شامل نویسهٔ پشتیبانی‌نشده است")
        path = "/etc/ppp/chap-secrets"
        with open(path, "r", encoding="utf-8") as f: lines = f.readlines()
        lines = [line for line in lines if not line.lstrip("# ").startswith(username + " ")]
        lines.append(f"{username} * {password} *\n")
        with open(path, "w", encoding="utf-8") as f: f.writelines(lines)
        return {"ok": True, "protocol": protocol, "username": username}
    if protocol == "openvpn":
        if not re.fullmatch(r"[a-z_][a-z0-9_-]{2,31}", username) or username == "root":
            raise ValueError("نام کاربری OpenVPN نامعتبر است")
        check = subprocess.run(["id", username], capture_output=True, text=True)
        identities = managed_openvpn_users()
        if check.returncode == 0 and username not in identities:
            raise ValueError("این نام قبلاً به یک حساب سیستم اختصاص داده شده است")
        if check.returncode != 0:
            subprocess.run(["useradd", "--no-create-home", "--shell", "/usr/sbin/nologin", username], check=True)
        subprocess.run(["chpasswd"], input=f"{username}:{password}\n", text=True, check=True)
        if username not in identities:
            with open("/etc/openvpn/codex6-users", "a", encoding="utf-8") as f: f.write(username + "\n")
        credentials = Path("/etc/openvpn/codex6-credentials")
        lines = credentials.read_text(encoding="utf-8").splitlines() if credentials.exists() else []
        lines = [line for line in lines if not line.startswith(username + "\t")]
        credentials.write_text("\n".join([*lines, username + "\t" + password]) + "\n", encoding="utf-8")
        os.chmod("/etc/openvpn/codex6-credentials", 0o600)
        return {"ok": True, "protocol": protocol, "username": username}
    raise ValueError("پروتکل پشتیبانی نمی‌شود")

def toggle_vpn_user(protocol, username, enabled):
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,32}", username): raise ValueError("نام کاربری نامعتبر است")
    if protocol == "l2tp":
        path = "/etc/ppp/chap-secrets"
        with open(path, "r", encoding="utf-8") as f: lines = f.readlines()
        out=[]; found=False
        for line in lines:
            stripped=line.lstrip("# ")
            if stripped.startswith(username + " "):
                found=True
                out.append((line.lstrip("# ") if enabled else "# " + line.lstrip("# ")))
            else: out.append(line)
        if not found: raise ValueError("کاربر پیدا نشد")
        with open(path, "w", encoding="utf-8") as f: f.writelines(out)
        return {"ok": True, "enabled": enabled, "username": username}
    if protocol == "openvpn":
        if username == "root" or username not in managed_openvpn_users():
            raise ValueError("کاربر مدیریت‌شده OpenVPN پیدا نشد")
        cmd = ["usermod", "-U" if enabled else "-L", username]
        subprocess.run(cmd, check=True)
        return {"ok": True, "enabled": enabled, "username": username}
    if protocol == "mikrotik":
        rows = rows_to_dicts(api_call(["/user/print", "detail=yes"]))
        row = next((x for x in rows if x.get("name") == username), None)
        if not row: raise ValueError("کاربر MikroTik پیدا نشد")
        api_call(["/user/enable" if enabled else "/user/disable", f"=.id={row['.id']}"])
        return {"ok": True, "enabled": enabled, "username": username}
    raise ValueError("پروتکل پشتیبانی نمی‌شود")

def delete_vpn_user(protocol, username):
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,32}", username): raise ValueError("نام کاربری نامعتبر است")
    if protocol == "l2tp":
        with open("/etc/ppp/chap-secrets", "r", encoding="utf-8") as f: lines=f.readlines()
        kept=[line for line in lines if not line.lstrip("# ").startswith(username + " ")]
        if len(kept)==len(lines): raise ValueError("کاربر پیدا نشد")
        with open("/etc/ppp/chap-secrets", "w", encoding="utf-8") as f: f.writelines(kept)
        return {"ok":True,"deleted":username}
    if protocol == "openvpn":
        if username == "root" or username not in managed_openvpn_users():
            raise ValueError("کاربر مدیریت‌شده OpenVPN پیدا نشد")
        if username == "mtvpn-ovpn": raise ValueError("حساب سرویس OpenVPN قابل حذف نیست")
        subprocess.run(["userdel", username], check=True)
        try:
            p=Path("/etc/openvpn/codex6-credentials"); lines=p.read_text().splitlines() if p.exists() else []
            p.write_text("\n".join(x for x in lines if not x.startswith(username+"\t")) + ("\n" if lines else ""))
        except OSError: pass
        try:
            p=Path("/etc/openvpn/codex6-users"); lines=p.read_text().splitlines() if p.exists() else []
            kept=[x for x in lines if x.strip()!=username]
            p.write_text("\n".join(kept) + ("\n" if kept else ""))
        except OSError: pass
        return {"ok":True,"deleted":username}
    if protocol == "mikrotik":
        if username == "admin": raise ValueError("کاربر اصلی MikroTik قابل حذف نیست")
        rows=rows_to_dicts(api_call(["/user/print","detail=yes"])); row=next((x for x in rows if x.get("name")==username),None)
        if not row: raise ValueError("کاربر MikroTik پیدا نشد")
        api_call(["/user/remove",f"=.id={row['.id']}"]); return {"ok":True,"deleted":username}
    raise ValueError("پروتکل پشتیبانی نمی‌شود")

def openvpn_config(username):
    cred=None; p=Path("/etc/openvpn/codex6-credentials")
    if p.exists():
        for line in p.read_text().splitlines():
            parts=line.split("\t",1)
            if len(parts)==2 and parts[0]==username: cred=parts[1]; break
    if cred is None: raise ValueError("رمز این کاربر در پنل ذخیره نشده و قابل بازیابی نیست")
    ca=""
    for candidate in Path("/etc/openvpn").rglob("ca.crt"):
        try: ca=candidate.read_text(); break
        except OSError: pass
    config=(f"client\ndev tun\nremote-random\nconnect-retry-max 0\nconnect-retry 2 10\n"
            f"resolv-retry infinite\nnobind\npersist-key\npersist-tun\nremote-cert-tls server\n"
            f"auth SHA1\ncipher AES-128-CBC\ndata-ciphers AES-128-GCM:AES-128-CBC\n"
            f"tls-version-min 1.2\nverb 3\n"
            f"<connection>\nremote {DOMAIN} 11942\nproto udp\n</connection>\n"
            f"<connection>\nremote {DOMAIN} 11941\nproto tcp-client\n</connection>\n"
            f"<auth-user-pass>\n{username}\n{cred}\n</auth-user-pass>\n")
    if ca: config += "<ca>\n"+ca+"</ca>\n"
    qr = subprocess.run(["qrencode", "-o", "-", "-t", "PNG"], input=config.encode(), capture_output=True) if shutil.which("qrencode") else None
    qr_data = "data:image/png;base64," + base64.b64encode(qr.stdout).decode() if qr and qr.returncode == 0 else ""
    return {"username": username, "filename": username + "-openvpn.ovpn", "config": config, "qr": qr_data}

def failover_bundle(username):
    """Return a portable bundle with TCP OpenVPN and UDP L2TP backup data."""
    ovpn = openvpn_config(username)
    psk = ""
    try:
        raw = Path("/etc/ipsec.secrets").read_text(encoding="utf-8", errors="ignore")
        match = re.search(r'PSK\s+["\']([^"\']+)["\']', raw)
        if match: psk = match.group(1)
    except OSError:
        pass
    ovpn_password = ""
    try:
        for line in Path("/etc/openvpn/codex6-credentials").read_text().splitlines():
            if line.startswith(username + "\t"):
                ovpn_password = line.split("\t", 1)[1]
                break
    except OSError:
        pass
    l2tp_password = ""
    try:
        for line in Path("/etc/ppp/chap-secrets").read_text().splitlines():
            parts = line.lstrip("# ").split()
            if len(parts) >= 3 and parts[0] == username:
                l2tp_password = parts[2]
                break
    except OSError:
        pass
    if not l2tp_password:
        raise ValueError("این کاربر هنوز به‌صورت Failover ساخته نشده است")
    l2tp = (f"سرور: {DOMAIN}\nپروتکل: L2TP/IPsec\nپورت‌ها: UDP 500, 4500, 1701\n"
            f"نام کاربری: {username}\nرمز عبور: {l2tp_password}\n"
            f"IPsec PSK: {psk}\n")
    readme = ("این بسته شامل مسیر اصلی OpenVPN روی TCP/11941 و مسیر پشتیبان L2TP/IPsec روی UDP است.\n"
              "در ویندوز ابتدا install-l2tp.ps1 را با دسترسی Administrator اجرا کنید؛ سپس OpenVPN Connect را با فایل openvpn-tcp.ovpn اجرا کنید.\n"
              "سوئیچ خودکار بین دو پروتکل به مدیر اتصال سیستم‌عامل نیاز دارد؛ فایل watchdog.ps1 وضعیت مسیر را بررسی و مسیر L2TP را در صورت قطعی فعال می‌کند.\n")
    watchdog = f'''$ErrorActionPreference = "SilentlyContinue"
$name = "{DOMAIN}-L2TP"
while ($true) {{
  $ok = (Test-NetConnection "{DOMAIN}" -Port 11941 -InformationLevel Quiet)
  if (-not $ok) {{ rasdial $name | Out-Null }} else {{ rasdial $name /disconnect | Out-Null }}
  Start-Sleep -Seconds 15
}}
'''
    installer = f'''$ErrorActionPreference = "Stop"
Add-VpnConnection -Name "{DOMAIN}-L2TP" -ServerAddress "{DOMAIN}" -TunnelType L2tp -L2tpPsk "{psk}" -AuthenticationMethod MSChapv2 -EncryptionLevel Required -RememberCredential -Force
Write-Host "L2TP backup profile created: {DOMAIN}-L2TP"
'''
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("openvpn-tcp.ovpn", ovpn["config"])
        z.writestr("l2tp-ipsec.txt", l2tp)
        z.writestr("install-l2tp.ps1", installer)
        z.writestr("watchdog.ps1", watchdog)
        z.writestr("README-fa.txt", readme)
    return {"username": username, "filename": username+"-failover.zip", "bundle":"data:application/zip;base64,"+base64.b64encode(buf.getvalue()).decode()}

def device_action(action, mac):
    if not re.fullmatch(r"[0-9A-Fa-f:]{17}", mac): raise ValueError("MAC نامعتبر است")
    if action == "disconnect_wifi":
        rows=rows_to_dicts(api_call(["/interface/wireless/registration-table/print","detail=yes"]))
        row=next((x for x in rows if x.get("mac-address","").lower()==mac.lower()),None)
        if not row: raise ValueError("دستگاه وای‌فای پیدا نشد")
        api_call(["/interface/wireless/registration-table/remove",f"=.id={row['.id']}"])
        return {"ok":True,"action":action,"mac":mac}
    if action == "make_static":
        rows=rows_to_dicts(api_call(["/ip/dhcp-server/lease/print","detail=yes"]))
        row=next((x for x in rows if x.get("mac-address","").lower()==mac.lower()),None)
        if not row: raise ValueError("اجاره DHCP پیدا نشد")
        api_call(["/ip/dhcp-server/lease/make-static",f"=.id={row['.id']}"])
        return {"ok":True,"action":action,"mac":mac}
    raise ValueError("عملیات پشتیبانی نمی‌شود")

def auth_ok(handler):
    if not PANEL_PASSWORD: return True
    supplied = handler.headers.get("X-Panel-Password", "")
    if supplied == PANEL_PASSWORD: return True
    header = handler.headers.get("Authorization", "")
    if header.startswith("Basic "):
        try:
            user, password = base64.b64decode(header[6:]).decode().split(":", 1)
            return user == PANEL_USER and password == PANEL_PASSWORD
        except Exception: return False
    return False

class Handler(BaseHTTPRequestHandler):
    def send_json(self, data, status=200):
        raw = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status); self.send_header("Content-Type", "application/json; charset=utf-8"); self.send_header("Cache-Control", "no-store"); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
    def do_GET(self):
        if urlparse(self.path).path == "/healthz":
            self.send_json({"ok": True})
            return
        if not auth_ok(self):
            self.send_response(401); self.send_header("WWW-Authenticate", 'Basic realm="VPN Panel"'); self.end_headers(); return
        parsed = urlparse(self.path)
        if parsed.path == "/":
            raw = HTML.read_bytes().replace(b"</style>", b'.side{grid-row:1!important}.main{grid-row:1!important}#overview:not(.show){display:none!important}.page.show{display:block!important;margin-top:0!important;padding-top:0!important}@media(max-width:1050px){.side{grid-row:2!important}.main{grid-row:1!important}}</style>').replace(b"</body>", b'<script src="/panel-extra.js?v=3"></script></body>'); self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.send_header("Cache-Control", "no-store, no-cache, must-revalidate"); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw); return
        if parsed.path == "/panel-extra.js":
            raw = EXTRA.read_bytes(); self.send_response(200); self.send_header("Content-Type", "application/javascript; charset=utf-8"); self.send_header("Cache-Control", "no-store, no-cache, must-revalidate"); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw); return
        try:
            if parsed.path == "/api/user/config":
                q=parse_qs(parsed.query); username=q.get("username", [""])[0]; protocol=q.get("protocol", ["openvpn"])[0]
                if protocol == "openvpn":
                    try: self.send_json(openvpn_config(username))
                    except ValueError: self.send_json({"username":username,"config":""})
                elif protocol == "failover":
                    try: self.send_json(failover_bundle(username))
                    except ValueError: self.send_json({"username":username,"bundle":""})
                else: self.send_json({"username":username,"protocol":protocol,"config":""})
                return
            if self.path == "/api/state": self.send_json({"router": router_state(), "server": server_state(), "users": users_state(), "panel_user": PANEL_USER})
            else: self.send_json({"error":"not found"}, 404)
        except Exception as exc: self.send_json({"error": str(exc)}, 500)
    def do_POST(self):
        if not auth_ok(self):
            self.send_response(401); self.send_header("WWW-Authenticate", 'Basic realm="VPN Panel"'); self.end_headers(); return
        try:
            if self.headers.get_content_type() != "application/json":
                self.send_json({"error": "درخواست باید JSON باشد"}, 415)
                return
            length = int(self.headers.get("Content-Length", "0"))
            if not 1 <= length <= 8192:
                self.send_json({"error": "اندازه درخواست نامعتبر است"}, 413)
                return
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError("درخواست نامعتبر است")
            if self.path == "/api/router/toggle":
                self.send_json(toggle_tunnel(body.get("name"), body.get("enabled")))
            elif self.path == "/api/user":
                self.send_json(create_vpn_user(body.get("protocol", ""), body.get("username", ""), body.get("password", "")))
            elif self.path == "/api/user/toggle":
                self.send_json(toggle_vpn_user(body.get("protocol", ""), body.get("username", ""), bool(body.get("enabled"))))
            elif self.path == "/api/user/delete":
                self.send_json(delete_vpn_user(body.get("protocol", ""), body.get("username", "")))
            elif self.path == "/api/device/action":
                self.send_json(device_action(body.get("action", ""), body.get("mac", "")))
            elif self.path == "/api/server/restart":
                service = body.get("service", "")
                if not re.fullmatch(r"(?:openvpn-server@codex6|openvpn-server@codexudp|strongswan-starter|xl2tpd|codex-sstp)", service): raise ValueError("unsupported service")
                result = safe_ssh(f"systemctl restart {service}"); self.send_json({"ok": result.returncode == 0, "output": result.stdout + result.stderr})
            else: self.send_json({"error":"not found"}, 404)
        except ValueError as exc: self.send_json({"error": str(exc)}, 400)
        except Exception as exc: self.send_json({"error": str(exc)}, 500)
    def log_message(self, *_): pass

if __name__ == "__main__":
    if not SSH_KEY and not LOCAL_SERVER:
        raise SystemExit("Set PANEL_LOCAL_SERVER=1 or PANEL_SSH_KEY before starting the panel")
    ThreadingHTTPServer((PANEL_BIND, PANEL_PORT), Handler).serve_forever()
