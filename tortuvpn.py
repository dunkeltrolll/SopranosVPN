"""
SopranosVPN
VPN por aplicativo: só o Discord (ou outro app que você escolher) passa pela
VPN do Proton (arquivo .conf WireGuard). O resto do PC continua normal.

Como funciona:
  - baixa o sing-box (1.10.7) + wintun (0.14.1) com verificação SHA-256 (só na 1ª vez)
  - cria um túnel (placa virtual) e manda para o Proton SÓ o tráfego do
    programa escolhido (regra por nome do processo)
  - o resto do tráfego sai direto, como sempre

Requisitos: Windows 10/11, Python 3.9+, `pip install customtkinter pillow`
Rode:       python tortuvpn.py   (ele pede permissão de administrador)
"""

import ctypes
import hashlib
import io
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

import customtkinter as ctk
import pystray
from PIL import Image, ImageDraw, ImageFilter, ImageOps, ImageTk

APP_NAME = "SopranosVPN"
DATA = Path(os.environ.get("APPDATA", str(Path.home()))) / "SopranosVPN"
BIN = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "SopranosVPN" / "bin"
CONF_SAVED = DATA / "proton.conf"
SETTINGS = DATA / "settings.json"
LOG_FILE = DATA / "sopranosvpn.log"
CFG_JSON = DATA / "config.json"
SINGBOX = BIN / "sing-box.exe"
SINGBOX_SHA_FILE = BIN / "sing-box.sha256"
WINTUN = BIN / "wintun.dll"

SINGBOX_VERSION = "1.10.7"
SINGBOX_ZIP_URL = (
    f"https://github.com/SagerNet/sing-box/releases/download/"
    f"v{SINGBOX_VERSION}/sing-box-{SINGBOX_VERSION}-windows-amd64.zip"
)
SINGBOX_ZIP_SHA256 = "3561fbbbc0e556159e642567f3643e11bd841c8136bc0a6683a80b94a4e5bde0"
SINGBOX_EXE_SHA256 = None  # Opcional: fixar SHA-256 do sing-box.exe extraído

WINTUN_VERSION = "0.14.1"
WINTUN_ZIP_URL = f"https://www.wintun.net/builds/wintun-{WINTUN_VERSION}.zip"
WINTUN_ZIP_SHA256 = "07c256185d6ee3652e09fa55c0b673e2624b565e02c4b9091c79ca7d2f24ef51"
WINTUN_DLL_SHA256 = "e5da8447dc2c320edc0fc52fa01885c103de8c118481f683643cacc3220dafce"

API_PORT = 9099
FW_RULE = "SopranosVPN-KillSwitch"
NOWIN = 0x08000000  # subprocess.CREATE_NO_WINDOW (134217728)

DISCORD_DOMAINS = [
    "discord.com",
    "discord.gg",
    "discordapp.com",
    "discordapp.net",
    "discord.media",
    "discordcdn.com",
    "discord.gift",
    "discord.new",
    "discordstatus.com",
    "discord.co",
    "dis.gd",
]

FONT = "Segoe UI"
BG = "#140D1C"
BG_OVERLAY = 0.28
CARD = "#1A1224"
TEXT = "#FFFFFF"
MUTED = "#D8B4FE"
BORDER = "#9D35F5"
HOVER = "#2A1B3D"
ACCENT = "#9D05FC"
ACCENT_H = "#B43BFF"
LINK = "#C04CFF"
LINK_H = "#E2A8FF"
GREEN = "#2FB67C"
AMBER = "#E8A23A"
RED = "#E5484D"
TONES = {"idle": "#B84DFF", "ok": GREEN, "wait": AMBER, "bad": RED}


def verify_sha256(data, expected, label):
    actual = hashlib.sha256(data).hexdigest().lower()
    if actual != expected.lower():
        raise RuntimeError(
            f"Falha na verificação SHA-256 de {label}!\n"
            f"Esperado: {expected.lower()}\n"
            f"Obtido:   {actual}\n\n"
            "Execução abortada por segurança."
        )
    return actual


def verify_installed_components():
    """Verifica SHA-256 de sing-box.exe e wintun.dll antes de cada execução."""
    if not SINGBOX.exists() or not WINTUN.exists():
        raise RuntimeError("Componentes (sing-box.exe / wintun.dll) não encontrados.")
    verify_sha256(WINTUN.read_bytes(), WINTUN_DLL_SHA256, "wintun.dll")
    expected_sb = SINGBOX_EXE_SHA256
    if not expected_sb:
        if not SINGBOX_SHA_FILE.exists():
            raise RuntimeError(
                "Hash de referência do sing-box.exe ausente. "
                "Remova a pasta bin e conecte novamente para baixar com verificação."
            )
        expected_sb = SINGBOX_SHA_FILE.read_text(encoding="utf-8").strip()
    verify_sha256(SINGBOX.read_bytes(), expected_sb, "sing-box.exe")


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def elevate():
    """Reabre o programa como administrador (necessário para criar o túnel)."""
    if getattr(sys, "frozen", False):
        params = " ".join(f'"{a}"' for a in sys.argv[1:])
    else:
        params = " ".join(f'"{a}"' for a in sys.argv)
    ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, params, None, 1)
    sys.exit(0)


def parse_conf(text):
    """Lê o .conf WireGuard do Proton e devolve só o que precisamos."""
    section = None
    data = {"interface": {}, "peer": {}}
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("["):
            section = line.strip("[]").strip().lower()
            continue
        if "=" not in line or section not in data:
            continue
        k, v = line.split("=", 1)
        data[section][k.strip().lower()] = v.strip()

    itf, peer = data["interface"], data["peer"]
    addrs = [a.strip() for a in itf["address"].split(",") if a.strip() and ":" not in a]
    addrs = [a if "/" in a else a + "/32" for a in addrs]
    dns = [d.strip() for d in itf.get("dns", "").split(",") if d.strip() and ":" not in d]
    host, port = peer["endpoint"].rsplit(":", 1)

    wg = {
        "private_key": itf["privatekey"],
        "addresses": addrs,
        "dns": dns[0] if dns else "10.2.0.1",
        "public_key": peer["publickey"],
        "server": host.strip("[]"),
        "port": int(port),
        "psk": peer.get("presharedkey"),
    }
    if not addrs:
        raise ValueError("o .conf não tem Address IPv4")
    return wg


def build_config(wg, procs, all_traffic=False, api_port=API_PORT, api_secret=""):
    """Gera a configuração do sing-box: só os processos escolhidos vão pro Proton."""
    names = sorted({n for p in procs for n in (p, p.lower())})
    outbound = {
        "type": "wireguard",
        "tag": "proton",
        "server": wg["server"],
        "server_port": wg["port"],
        "local_address": wg["addresses"],
        "private_key": wg["private_key"],
        "peer_public_key": wg["public_key"],
        "mtu": 1420,
    }
    if wg.get("psk"):
        outbound["pre_shared_key"] = wg["psk"]

    return {
        "log": {"level": "info", "timestamp": True},
        "dns": {
            "servers": [
                {"tag": "dns-tunnel", "address": f"udp://{wg['dns']}", "detour": "proton"},
                {"tag": "dns-local", "address": "udp://1.1.1.1"},
                {"tag": "dns-empty", "address": "rcode://success"},
            ],
            "rules": [
                {"domain_suffix": DISCORD_DOMAINS, "query_type": ["AAAA"], "server": "dns-empty"},
                {"domain_suffix": DISCORD_DOMAINS, "server": "dns-tunnel"},
            ],
            "final": "dns-local",
        },
        "inbounds": [
            {
                "type": "tun",
                "tag": "tun-in",
                "interface_name": f"SopranosVPN-{secrets.token_hex(2)}",
                "address": ["172.19.0.1/30", "fdfe:dcba:9876::1/126"],
                "auto_route": True,
                "strict_route": False,
            }
        ],
        "outbounds": [
            outbound,
            {"type": "direct", "tag": "direct"},
            {"type": "block", "tag": "block"},
            {"type": "dns", "tag": "dns-out"},
        ],
        "route": {
            "rules": [
                {"port": 53, "outbound": "dns-out"},
                {"process_name": names, "ip_version": 6, "outbound": "block"},
                {"process_name": names, "outbound": "proton"},
            ],
            "final": "proton" if all_traffic else "direct",
            "auto_detect_interface": True,
        },
        "experimental": {
            "clash_api": {
                "external_controller": f"127.0.0.1:{api_port}",
                "secret": api_secret,
            }
        },
    }


def find_discord():
    base = Path(os.environ.get("LOCALAPPDATA", ""))
    for folder, exe in (
        ("Discord", "Discord.exe"),
        ("DiscordPTB", "DiscordPTB.exe"),
        ("DiscordCanary", "DiscordCanary.exe"),
    ):
        apps = sorted(
            (base / folder).glob("app-*"),
            key=lambda p: [int(x) if x.isdigit() else 0 for x in p.name[4:].split(".")],
        )
        for a in reversed(apps):
            if (a / exe).exists():
                return str(a / exe)
    return None


def launch_app(path):
    p = Path(path)
    upd = p.parent.parent / "Update.exe"
    if p.parent.name.startswith("app-") and upd.exists():
        subprocess.Popen([str(upd), "--processStart", p.name], creationflags=NOWIN)
        return
    subprocess.Popen([str(p)], cwd=str(p.parent))


def is_running(exe_name):
    try:
        out = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {exe_name}"],
            capture_output=True,
            text=True,
            creationflags=NOWIN,
        ).stdout
        return exe_name.lower() in out.lower()
    except Exception:
        return False


def http_get(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": APP_NAME})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def ensure_components(progress):
    """Baixa sing-box (1.10.7) e wintun (0.14.1) com verificação SHA-256 na 1ª execução."""
    BIN.mkdir(parents=True, exist_ok=True)
    if not SINGBOX.exists() or not SINGBOX_SHA_FILE.exists():
        progress(f"Baixando sing-box {SINGBOX_VERSION} (só na 1ª vez)…")
        data = http_get(SINGBOX_ZIP_URL, 300)
        verify_sha256(data, SINGBOX_ZIP_SHA256, f"sing-box-{SINGBOX_VERSION}-windows-amd64.zip")
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for m in z.namelist():
                if m.lower().endswith((".exe", ".dll")):
                    content = z.read(m)
                    dest = BIN / Path(m).name
                    if dest.name.lower() == "sing-box.exe":
                        exe_hash = hashlib.sha256(content).hexdigest().lower()
                        if SINGBOX_EXE_SHA256:
                            verify_sha256(content, SINGBOX_EXE_SHA256, "sing-box.exe")
                        dest.write_bytes(content)
                        SINGBOX_SHA_FILE.write_text(exe_hash, encoding="utf-8")
                    else:
                        dest.write_bytes(content)
        if not SINGBOX.exists():
            raise RuntimeError("não achei o sing-box.exe dentro do zip baixado")

    if not WINTUN.exists():
        progress(f"Baixando driver de rede (wintun {WINTUN_VERSION})…")
        data = http_get(WINTUN_ZIP_URL, 120)
        verify_sha256(data, WINTUN_ZIP_SHA256, f"wintun-{WINTUN_VERSION}.zip")
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            dll_bytes = z.read("wintun/bin/amd64/wintun.dll")
        verify_sha256(dll_bytes, WINTUN_DLL_SHA256, "wintun.dll")
        WINTUN.write_bytes(dll_bytes)


def free_port(preferred):
    for port in (preferred, 0):
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", port))
            return s.getsockname()[1]
        except OSError:
            pass
        finally:
            s.close()
    return preferred


def kill_leftovers():
    """Fecha sing-box esquecido de uma execução anterior (ele segura a porta e o túnel)."""
    subprocess.run(
        ["taskkill", "/IM", "sing-box.exe"],
        capture_output=True,
        creationflags=NOWIN,
    )
    time.sleep(0.5)
    subprocess.run(
        ["taskkill", "/F", "/IM", "sing-box.exe"],
        capture_output=True,
        creationflags=NOWIN,
    )


def fw_block(path):
    subprocess.run(
        [
            "netsh",
            "advfirewall",
            "firewall",
            "add",
            "rule",
            f"name={FW_RULE}",
            "dir=out",
            "action=block",
            f"program={path}",
            "enable=yes",
        ],
        capture_output=True,
        creationflags=NOWIN,
    )


def fw_unblock():
    subprocess.run(
        [
            "netsh",
            "advfirewall",
            "firewall",
            "delete",
            "rule",
            f"name={FW_RULE}",
        ],
        capture_output=True,
        creationflags=NOWIN,
    )


def load_settings():
    try:
        return json.loads(SETTINGS.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_settings(d):
    DATA.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(d), encoding="utf-8")


class VpnCore:
    def __init__(self):
        self.proc = None
        self.log = []
        self.port = API_PORT
        self.secret = ""

    def _api_request(self, path, timeout):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            headers={"Authorization": f"Bearer {self.secret}"},
        )
        return opener.open(req, timeout=timeout).read()

    def _pump(self, proc):
        with open(LOG_FILE, "w", encoding="utf-8", errors="replace") as f:
            for line in proc.stdout:
                self.log.append(line.rstrip())
                self.log = self.log[-60:]
                f.write(line)
                f.flush()

    def _api_up(self):
        try:
            self._api_request("/version", timeout=2)
            return True
        except Exception:
            return False

    def start(self, wg, procs, all_traffic=False):
        DATA.mkdir(parents=True, exist_ok=True)
        verify_installed_components()
        kill_leftovers()
        time.sleep(1)
        self.port = free_port(API_PORT)
        self.secret = secrets.token_hex(24)
        CFG_JSON.write_text(
            json.dumps(build_config(wg, procs, all_traffic, self.port, self.secret), indent=2),
            encoding="utf-8",
        )
        try:
            chk = subprocess.run(
                [str(SINGBOX), "check", "-c", str(CFG_JSON)],
                capture_output=True,
                text=True,
                cwd=str(BIN),
                creationflags=NOWIN,
            )
            if chk.returncode != 0:
                raise RuntimeError("Configuração recusada:\n" + (chk.stderr or chk.stdout)[-700:])

            self.log = []
            self.proc = subprocess.Popen(
                [str(SINGBOX), "run", "-c", str(CFG_JSON)],
                cwd=str(BIN),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=NOWIN,
            )
            threading.Thread(target=self._pump, args=(self.proc,), daemon=True).start()

            for _ in range(50):
                time.sleep(0.5)
                if self.proc.poll() is not None:
                    raise RuntimeError("O túnel fechou ao iniciar:\n" + "\n".join(self.log[-8:]))
                tun_ready = any("sing-box started (" in line for line in self.log)
                if tun_ready and self._api_up():
                    subprocess.run(
                        ["ipconfig", "/flushdns"],
                        capture_output=True,
                        creationflags=NOWIN,
                    )
                    return

            self.stop()
            raise RuntimeError("Tempo esgotado ao subir o túnel.\n" + "\n".join(self.log[-8:]))
        finally:
            try:
                CFG_JSON.unlink()
            except Exception:
                pass

    def stop(self):
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            p.terminate()
            try:
                p.wait(5)
            except Exception:
                p.kill()

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def delay(self):
        """Ping (ms) medido de dentro do túnel até a internet."""
        try:
            raw = self._api_request(
                "/proxies/proton/delay?url=https%3A%2F%2Fcp.cloudflare.com%2Fgenerate_204&timeout=4000",
                timeout=6,
            )
            return json.loads(raw)["delay"]
        except Exception:
            return None


def _hex_to_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i : i + 2], 16) for i in (0, 2, 4))


def _rounded_mask(w, h, r):
    scale = 2
    m = Image.new("L", (w * scale, h * scale), 0)
    d = ImageDraw.Draw(m)
    d.rounded_rectangle((0, 0, w * scale - 1, h * scale - 1), radius=r * scale, fill=255)
    return m.resize((w, h), Image.Resampling.LANCZOS)


def _make_glass_card(bg_rgb, x, y, w, h, radius, tint=(18, 8, 30, 128), border=(157, 53, 245, 225), glow=(157, 5, 252, 110), pad=10):
    """Recorta a região da foto de fundo, aplica blur + vidro roxo escuro + borda com glow suave."""
    bw, bh = bg_rgb.size
    x0, y0 = x - pad, y - pad
    cw, ch = w + pad * 2, h + pad * 2

    # Base transparente do tamanho do card + margem de glow
    out = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))

    # 1) Glow externo suave
    if glow and glow[3] > 0:
        gl = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        gd = ImageDraw.Draw(gl)
        gd.rounded_rectangle((pad, pad, pad + w - 1, pad + h - 1), radius=radius, outline=glow, width=3)
        gl = gl.filter(ImageFilter.GaussianBlur(radius=4.5))
        out = Image.alpha_composite(out, gl)

    # 2) Recorte da foto + GaussianBlur + camada escura semitransparente com leve tom roxo
    cx0, cy0 = max(0, x), max(0, y)
    cx1, cy1 = min(bw, x + w), min(bh, y + h)
    crop = Image.new("RGB", (w, h), (20, 13, 28))
    if cx1 > cx0 and cy1 > cy0:
        crop.paste(bg_rgb.crop((cx0, cy0, cx1, cy1)), (cx0 - x, cy0 - y))
    blurred = crop.filter(ImageFilter.GaussianBlur(radius=10)).convert("RGBA")
    tinted = Image.alpha_composite(blurred, Image.new("RGBA", (w, h), tint))

    mask = _rounded_mask(w, h, radius)
    glass = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    glass.paste(tinted, (0, 0), mask)
    out.paste(glass, (pad, pad), glass)

    # 3) Borda arredondada nítida (2x supersampling)
    scale = 2
    b_img = Image.new("RGBA", (w * scale, h * scale), (0, 0, 0, 0))
    bd = ImageDraw.Draw(b_img)
    bd.rounded_rectangle((1, 1, w * scale - 2, h * scale - 2), radius=radius * scale, outline=border, width=3)
    b_img = b_img.resize((w, h), Image.Resampling.LANCZOS)
    out = Image.alpha_composite(out, Image.new("RGBA", (cw, ch), (0, 0, 0, 0)))
    out.paste(b_img, (pad, pad), b_img)
    return out


def _make_gradient_button(w, h, radius, c1, c2, border, glow, text, text_color="#FFFFFF", pad=12):
    """Gera botão com degradê roxo diagonal, brilho externo e borda lavanda."""
    cw, ch = w + pad * 2, h + pad * 2
    out = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))

    # Glow externo
    gl = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    gd = ImageDraw.Draw(gl)
    gd.rounded_rectangle((pad, pad, pad + w - 1, pad + h - 1), radius=radius, fill=glow)
    gl = gl.filter(ImageFilter.GaussianBlur(radius=7))
    out = Image.alpha_composite(out, gl)

    # Degradê linear suave (topo-esq -> base-dir) com realce neon no canto inferior direito
    grad = Image.new("RGBA", (w, h), (0, 0, 0, 255))
    px = grad.load()
    r1, g1, b1 = c1
    r2, g2, b2 = c2
    denom = max(1, (w - 1) * 0.7 + (h - 1) * 0.3)
    for yy in range(h):
        for xx in range(w):
            t = min(1.0, max(0.0, (xx * 0.7 + yy * 0.3) / denom))
            # leve brilho no topo
            top_hi = max(0.0, 1.0 - yy / (h * 0.45)) * 0.14
            r = min(255, int(r1 + (r2 - r1) * t + 180 * top_hi))
            g = min(255, int(g1 + (g2 - g1) * t + 110 * top_hi))
            b = min(255, int(b1 + (b2 - b1) * t + 255 * top_hi))
            px[xx, yy] = (r, g, b, 240)

    mask = _rounded_mask(w, h, radius)
    btn = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    btn.paste(grad, (0, 0), mask)
    out.paste(btn, (pad, pad), btn)

    # Borda brilhante
    scale = 2
    b_img = Image.new("RGBA", (w * scale, h * scale), (0, 0, 0, 0))
    bd = ImageDraw.Draw(b_img)
    bd.rounded_rectangle((1, 1, w * scale - 2, h * scale - 2), radius=radius * scale, outline=border, width=3)
    b_img = b_img.resize((w, h), Image.Resampling.LANCZOS)
    out.paste(b_img, (pad, pad), b_img)
    return out


def _make_shield_emblem(color_hex, size=72, pad=10):
    """Desenha um círculo translúcido com glow e um escudo vetorial (2x supersampling)."""
    r, g, b = _hex_to_rgb(color_hex)
    cw = size + pad * 2
    scale = 2
    S = cw * scale
    p = pad * scale
    sz = size * scale

    # Glow do anel
    gl = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    gd = ImageDraw.Draw(gl)
    gd.ellipse((p, p, p + sz - 1, p + sz - 1), outline=(r, g, b, 190), width=8)
    gl = gl.filter(ImageFilter.GaussianBlur(radius=9))

    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    img = Image.alpha_composite(img, gl)
    d = ImageDraw.Draw(img)

    # Fundo translúcido do círculo + anel nítido
    d.ellipse((p, p, p + sz - 1, p + sz - 1), fill=(26, 12, 42, 155), outline=(r, g, b, 245), width=4)

    # Escudo centralizado
    cx, cy = S // 2, S // 2
    sw, sh = int(sz * 0.42), int(sz * 0.48)
    pts = [
        (cx, cy - sh // 2),
        (cx + sw // 2, cy - int(sh * 0.32)),
        (cx + int(sw * 0.44), cy + int(sh * 0.14)),
        (cx, cy + sh // 2),
        (cx - int(sw * 0.44), cy + int(sh * 0.14)),
        (cx - sw // 2, cy - int(sh * 0.32)),
    ]
    d.polygon(pts, fill=(r, g, b, 45), outline=(r, g, b, 255))
    d.line(pts + [pts[0]], fill=(r, g, b, 255), width=4, joint="curve")

    return img.resize((cw, cw), Image.Resampling.LANCZOS)


class App(ctk.CTk):
    W = 400
    H_CLOSED = 570
    H_OPEN = 790
    OPTS_BTN_Y = 504
    OPTS_BTN_H = 36
    OPTS_W = 344
    OPTS_H = 200

    def __init__(self, start_minimized=False):
        super().__init__()
        ctk.set_appearance_mode("dark")
        self.title("SopranosVPN")

        res_dir = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
        bg_path = res_dir / "sopranos_bg.png"
        logo_path = res_dir / "sopranos_logo.png"
        icon_path = res_dir / "sopranos_icon.ico"

        self._bg_src = Image.open(bg_path).convert("RGB")
        self._logo_pil = self._make_rounded_logo(Image.open(logo_path).convert("RGBA"), 38, 8)
        self._tray_img = Image.open(logo_path).convert("RGBA").resize((64, 64), Image.Resampling.LANCZOS)
        self._tray = None
        self.iconbitmap(str(icon_path))

        self.geometry(f"{self.W}x{self.H_CLOSED}")
        self.resizable(False, False)
        self.configure(fg_color=BG)

        self.core = VpnCore()
        self.settings = load_settings()
        self.app_path = self.settings.get("app_path") or ""
        self.connected = False
        self.busy = False
        self.opts_open = False
        self._tone = "idle"
        self._status_txt = "Desconectado"
        self._ping_txt = ""
        self._hint_txt = ""

        # Canvas principal ocupando toda a janela (glassmorphism real)
        self.canvas = tk.Canvas(
            self,
            width=self.W,
            height=self.H_CLOSED,
            bg=BG,
            highlightthickness=0,
            bd=0,
        )
        self.canvas.place(x=0, y=0, relwidth=1, relheight=1)

        # Pré-gera emblemas de escudo para cada estado
        self._emblems = {
            tone: ImageTk.PhotoImage(_make_shield_emblem(color, size=68, pad=10))
            for tone, color in TONES.items()
        }
        self._logo_tk = ImageTk.PhotoImage(self._logo_pil)

        # Pré-gera botões de degradê (Conectar / Conectando)
        self._btn_connect_norm = ImageTk.PhotoImage(
            _make_gradient_button(
                344, 52, 16,
                (62, 3, 132), (157, 5, 252),
                (205, 130, 255, 240), (157, 5, 252, 130),
                "Conectar",
            )
        )
        self._btn_connect_hov = ImageTk.PhotoImage(
            _make_gradient_button(
                344, 52, 16,
                (82, 10, 168), (182, 42, 255),
                (228, 175, 255, 255), (178, 30, 255, 165),
                "Conectar",
            )
        )
        self._btn_connect_dis = ImageTk.PhotoImage(
            _make_gradient_button(
                344, 52, 16,
                (48, 22, 78), (78, 36, 122),
                (140, 95, 185, 180), (100, 30, 160, 70),
                "Conectando",
            )
        )

        # Referências de imagens vivas (evita GC do Tkinter)
        self._bg_height = None
        self._bg_rgb = None
        self._bg_tk = None
        self._glass_refs = {}
        self._cid = {}

        self._build_canvas_ui(self.H_CLOSED)

        # Painel de Opções (widgets CTk sólidos escuros em card abaixo)
        self.opts = ctk.CTkFrame(
            self,
            width=self.OPTS_W,
            height=self.OPTS_H,
            fg_color=CARD,
            corner_radius=14,
            border_width=1,
            border_color=BORDER,
        )
        self.opts.pack_propagate(False)
        self.kill_var = ctk.BooleanVar(value=self.settings.get("kill", True))
        self.test_var = ctk.BooleanVar(value=False)

        ctk.CTkSwitch(
            self.opts,
            text="Kill switch",
            variable=self.kill_var,
            progress_color=ACCENT,
            text_color=TEXT,
            font=(FONT, 13),
            command=self._save,
        ).pack(anchor="w", padx=16, pady=(14, 0))
        ctk.CTkLabel(
            self.opts,
            text="Bloqueia o app se o túnel cair",
            height=18,
            font=(FONT, 11),
            text_color=MUTED,
        ).pack(anchor="w", padx=16, pady=(2, 10))

        ctk.CTkSwitch(
            self.opts,
            text="Modo teste",
            variable=self.test_var,
            progress_color=ACCENT,
            text_color=TEXT,
            font=(FONT, 13),
        ).pack(anchor="w", padx=16)
        ctk.CTkLabel(
            self.opts,
            text="Manda o PC inteiro pela VPN (só para diagnóstico)",
            height=18,
            font=(FONT, 11),
            text_color=MUTED,
        ).pack(anchor="w", padx=16, pady=(2, 10))

        row = ctk.CTkFrame(self.opts, fg_color="transparent")
        row.pack(fill="x", padx=10, pady=(0, 10))
        for txt, cmd in (("Abrir log", self.open_log), ("Trocar .conf", self.change_conf)):
            ctk.CTkButton(
                row,
                text=txt,
                height=30,
                corner_radius=8,
                fg_color="transparent",
                hover_color=HOVER,
                text_color=LINK,
                font=(FONT, 12),
                command=cmd,
            ).pack(side="left", padx=4)

        self.opts.tkraise()
        self._refresh_app_label()
        self.protocol("WM_DELETE_WINDOW", self.hide_to_tray)
        self._init_tray()
        if start_minimized:
            self.withdraw()

    @staticmethod
    def _make_rounded_logo(img_rgba, size, radius):
        fitted = ImageOps.fit(img_rgba, (size, size), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
        mask = _rounded_mask(size, size, radius)
        out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        out.paste(fitted, (0, 0), mask)
        return out

    def _render_bg_rgb(self, height):
        fitted = ImageOps.fit(
            self._bg_src,
            (self.W, height),
            method=Image.Resampling.LANCZOS,
            centering=(0.5, 0.5),
        )
        return Image.blend(fitted, Image.new("RGB", (self.W, height), (0, 0, 0)), BG_OVERLAY)

    def _render_glass_assets(self, bg_rgb):
        """Gera todas as imagens glassmórficas (cards + botões normal/hover) a partir do fundo atual."""
        g = {}
        g["head"] = ImageTk.PhotoImage(_make_glass_card(bg_rgb, 28, 20, 344, 58, 14))
        g["hero"] = ImageTk.PhotoImage(_make_glass_card(bg_rgb, 28, 92, 344, 184, 20))
        g["app"] = ImageTk.PhotoImage(_make_glass_card(bg_rgb, 28, 290, 344, 72, 14))

        # Botão Desconectar (vidro com borda neon forte)
        g["disc_norm"] = ImageTk.PhotoImage(
            _make_glass_card(
                bg_rgb, 28, 378, 344, 52, 16,
                tint=(26, 10, 44, 150), border=(180, 76, 255, 245), glow=(157, 5, 252, 140), pad=12,
            )
        )
        g["disc_hov"] = ImageTk.PhotoImage(
            _make_glass_card(
                bg_rgb, 28, 378, 344, 52, 16,
                tint=(44, 16, 74, 165), border=(215, 130, 255, 255), glow=(180, 40, 255, 175), pad=12,
            )
        )

        # Botão Abrir app (vidro)
        g["open_norm"] = ImageTk.PhotoImage(
            _make_glass_card(
                bg_rgb, 28, 444, 344, 42, 12,
                tint=(18, 8, 30, 125), border=(142, 53, 216, 215), glow=(140, 20, 230, 90), pad=10,
            )
        )
        g["open_hov"] = ImageTk.PhotoImage(
            _make_glass_card(
                bg_rgb, 28, 444, 344, 42, 12,
                tint=(38, 16, 62, 150), border=(185, 95, 255, 245), glow=(165, 40, 255, 135), pad=10,
            )
        )

        # Botão Opções (pílula vidro)
        g["opts_norm"] = ImageTk.PhotoImage(
            _make_glass_card(
                bg_rgb, 136, 504, 128, 36, 12,
                tint=(18, 8, 30, 130), border=(142, 53, 216, 215), glow=(140, 20, 230, 90), pad=10,
            )
        )
        g["opts_hov"] = ImageTk.PhotoImage(
            _make_glass_card(
                bg_rgb, 136, 504, 128, 36, 12,
                tint=(38, 16, 62, 155), border=(185, 95, 255, 245), glow=(165, 40, 255, 135), pad=10,
            )
        )
        return g

    def _bind_canvas_btn(self, tag, on_click, on_enter, on_leave):
        self.canvas.tag_bind(tag, "<Button-1>", lambda _e: on_click())
        self.canvas.tag_bind(tag, "<Enter>", lambda _e: (self.canvas.configure(cursor="hand2"), on_enter()))
        self.canvas.tag_bind(tag, "<Leave>", lambda _e: (self.canvas.configure(cursor=""), on_leave()))

    def _build_canvas_ui(self, height):
        self._bg_height = height
        self._bg_rgb = self._render_bg_rgb(height)
        self._bg_tk = ImageTk.PhotoImage(self._bg_rgb)
        self._glass_refs = self._render_glass_assets(self._bg_rgb)
        c = self.canvas

        # 1) Fundo
        self._cid["bg"] = c.create_image(0, 0, anchor="nw", image=self._bg_tk)

        # 2) Card Cabeçalho
        self._cid["head"] = c.create_image(28 - 10, 20 - 10, anchor="nw", image=self._glass_refs["head"])
        c.create_image(42, 30, anchor="nw", image=self._logo_tk)
        c.create_text(92, 49, anchor="w", text="SopranosVPN", fill=TEXT, font=(FONT, 20, "bold"))

        # 3) Card Status (Hero)
        self._cid["hero"] = c.create_image(28 - 10, 92 - 10, anchor="nw", image=self._glass_refs["hero"])
        self._cid["emblem"] = c.create_image(200, 146, anchor="center", image=self._emblems[self._tone])
        self._cid["status_dot"] = c.create_text(104, 205, anchor="e", text="●", fill=TONES[self._tone], font=(FONT, 12))
        self._cid["status"] = c.create_text(204, 205, anchor="center", text=self._status_txt, fill=TEXT, font=(FONT, 22, "bold"))
        self._cid["ping"] = c.create_text(200, 236, anchor="center", text=self._ping_txt, fill=MUTED, font=(FONT, 11))
        self._cid["hint"] = c.create_text(
            200, 258, anchor="center", text=self._hint_txt, fill=TEXT, font=(FONT, 10), width=312, justify="center"
        )
        self._reposition_status_dot()

        # 4) Card Aplicativo
        self._cid["app"] = c.create_image(28 - 10, 290 - 10, anchor="nw", image=self._glass_refs["app"])
        c.create_text(46, 311, anchor="w", text="Aplicativo", fill=MUTED, font=(FONT, 10))
        self._cid["app_name"] = c.create_text(46, 338, anchor="w", text="Nenhum", fill=TEXT, font=(FONT, 13, "bold"))
        self._cid["trocar_hit"] = c.create_rectangle(292, 306, 362, 346, fill="", outline="", tags=("btn_trocar",))
        self._cid["trocar_txt"] = c.create_text(
            354, 326, anchor="e", text="Trocar", fill=LINK, font=(FONT, 11, "bold"), tags=("btn_trocar",)
        )
        self._bind_canvas_btn(
            "btn_trocar",
            self.choose_app,
            lambda: c.itemconfigure(self._cid["trocar_txt"], fill=LINK_H),
            lambda: c.itemconfigure(self._cid["trocar_txt"], fill=LINK),
        )

        # 5) Botão Conectar / Desconectar
        self._cid["main_img"] = c.create_image(
            28 - 12, 378 - 12, anchor="nw", image=self._btn_connect_norm, tags=("btn_main",)
        )
        self._cid["main_txt"] = c.create_text(
            200, 404, anchor="center", text="Conectar", fill=TEXT, font=(FONT, 14, "bold"), tags=("btn_main",)
        )
        self._bind_canvas_btn(
            "btn_main",
            self.toggle,
            lambda: self._update_main_btn(hover=True),
            lambda: self._update_main_btn(hover=False),
        )

        # 6) Botão Abrir app
        self._cid["open_img"] = c.create_image(
            28 - 10, 444 - 10, anchor="nw", image=self._glass_refs["open_norm"], tags=("btn_open",)
        )
        self._cid["open_txt"] = c.create_text(
            200, 465, anchor="center", text="Abrir app", fill=MUTED, font=(FONT, 12), tags=("btn_open",)
        )
        self._bind_canvas_btn(
            "btn_open",
            self.open_app,
            lambda: (
                c.itemconfigure(self._cid["open_img"], image=self._glass_refs["open_hov"]),
                c.itemconfigure(self._cid["open_txt"], fill=TEXT),
            ),
            lambda: (
                c.itemconfigure(self._cid["open_img"], image=self._glass_refs["open_norm"]),
                c.itemconfigure(self._cid["open_txt"], fill=MUTED),
            ),
        )

        # 7) Botão Opções
        self._cid["opts_img"] = c.create_image(
            136 - 10, 504 - 10, anchor="nw", image=self._glass_refs["opts_norm"], tags=("btn_opts",)
        )
        self._cid["opts_txt"] = c.create_text(
            200, 522, anchor="center", text="Opções  ▾", fill=MUTED, font=(FONT, 11), tags=("btn_opts",)
        )
        self._bind_canvas_btn(
            "btn_opts",
            self.toggle_opts,
            lambda: (
                c.itemconfigure(self._cid["opts_img"], image=self._glass_refs["opts_hov"]),
                c.itemconfigure(self._cid["opts_txt"], fill=TEXT),
            ),
            lambda: (
                c.itemconfigure(self._cid["opts_img"], image=self._glass_refs["opts_norm"]),
                c.itemconfigure(self._cid["opts_txt"], fill=MUTED),
            ),
        )

    def _reposition_status_dot(self):
        bbox = self.canvas.bbox(self._cid["status"])
        if bbox:
            self.canvas.coords(self._cid["status_dot"], bbox[0] - 8, 205)

    def _refresh_bg_and_glass(self, height):
        if height == self._bg_height:
            return
        self._bg_height = height
        self._bg_rgb = self._render_bg_rgb(height)
        self._bg_tk = ImageTk.PhotoImage(self._bg_rgb)
        self._glass_refs = self._render_glass_assets(self._bg_rgb)
        c = self.canvas
        c.configure(height=height)
        c.itemconfigure(self._cid["bg"], image=self._bg_tk)
        c.itemconfigure(self._cid["head"], image=self._glass_refs["head"])
        c.itemconfigure(self._cid["hero"], image=self._glass_refs["hero"])
        c.itemconfigure(self._cid["app"], image=self._glass_refs["app"])
        c.itemconfigure(self._cid["open_img"], image=self._glass_refs["open_norm"])
        c.itemconfigure(self._cid["opts_img"], image=self._glass_refs["opts_norm"])
        self._update_main_btn(hover=False)

    def _update_main_btn(self, hover=False):
        c = self.canvas
        if self.busy:
            c.itemconfigure(self._cid["main_img"], image=self._btn_connect_dis)
            c.itemconfigure(self._cid["main_txt"], text="Conectando…", fill=MUTED)
        elif self.connected:
            img = self._glass_refs["disc_hov"] if hover else self._glass_refs["disc_norm"]
            c.itemconfigure(self._cid["main_img"], image=img)
            c.itemconfigure(self._cid["main_txt"], text="Desconectar", fill=LINK_H if hover else MUTED)
        else:
            img = self._btn_connect_hov if hover else self._btn_connect_norm
            c.itemconfigure(self._cid["main_img"], image=img)
            c.itemconfigure(self._cid["main_txt"], text="Conectar", fill=TEXT)

    def toggle_opts(self):
        self.opts_open = not self.opts_open
        if self.opts_open:
            y_opts = self.OPTS_BTN_Y + self.OPTS_BTN_H + 12
            self.geometry(f"{self.W}x{self.H_OPEN}")
            self._refresh_bg_and_glass(self.H_OPEN)
            self.canvas.itemconfigure(self._cid["opts_txt"], text="Opções  ▴")
            self.opts.place(x=28, y=y_opts)
            self.opts.tkraise()
        else:
            self.opts.place_forget()
            self.geometry(f"{self.W}x{self.H_CLOSED}")
            self._refresh_bg_and_glass(self.H_CLOSED)
            self.canvas.itemconfigure(self._cid["opts_txt"], text="Opções  ▾")

    def _refresh_app_label(self):
        name = Path(self.app_path).name if self.app_path else "Nenhum"
        self.canvas.itemconfigure(self._cid["app_name"], text=name)

    def _save(self):
        save_settings({"app_path": self.app_path, "kill": bool(self.kill_var.get())})

    def _style_main(self, connected):
        self._update_main_btn(hover=False)

    def _set(self, status=None, ping=None, hint=None, tone=None):
        c = self.canvas
        if status is not None:
            self._status_txt = status
            c.itemconfigure(self._cid["status"], text=status)
            self._reposition_status_dot()
            self._update_tray()
        if ping is not None:
            self._ping_txt = ping.strip()
            c.itemconfigure(self._cid["ping"], text=self._ping_txt)
        if hint is not None:
            self._hint_txt = hint
            c.itemconfigure(self._cid["hint"], text=hint)
        if tone is not None:
            self._tone = tone
            c.itemconfigure(self._cid["status_dot"], fill=TONES[tone])
            c.itemconfigure(self._cid["emblem"], image=self._emblems[tone])

    def choose_app(self):
        if self.connected or self.busy:
            messagebox.showinfo(APP_NAME, "Desconecte antes de trocar o app.")
            return
        f = filedialog.askopenfilename(title="Escolha o programa (.exe)", filetypes=[("Programa", "*.exe")])
        if f:
            self.app_path = f
            self._save()
            self._refresh_app_label()

    def change_conf(self):
        if self.connected or self.busy:
            messagebox.showinfo(APP_NAME, "Desconecte antes de trocar o .conf.")
            return
        self.load_wg(force_pick=True)

    def open_log(self):
        if LOG_FILE.exists():
            os.startfile(str(LOG_FILE))
        else:
            messagebox.showinfo(APP_NAME, "Ainda não tem log. Conecte primeiro.")

    def load_wg(self, force_pick=False):
        if force_pick or not CONF_SAVED.exists():
            kw = {}
            dl = Path.home() / "Downloads"
            if dl.exists():
                kw["initialdir"] = str(dl)
            f = filedialog.askopenfilename(
                title="Escolha o arquivo .conf que você baixou do Proton",
                filetypes=[("WireGuard (*.conf)", "*.conf"), ("Todos", "*.*")],
                **kw,
            )
            if not f:
                return None
            DATA.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, CONF_SAVED)
        try:
            return parse_conf(CONF_SAVED.read_text(encoding="utf-8-sig"))
        except Exception as e:
            messagebox.showerror(APP_NAME, f"Não consegui ler o .conf: {e}")
            try:
                CONF_SAVED.unlink()
            except Exception:
                pass
            return None

    def toggle(self):
        if self.busy:
            return
        if self.connected:
            self.disconnect()
        else:
            self.connect()

    def connect(self):
        if not self.app_path or not Path(self.app_path).exists():
            messagebox.showinfo(APP_NAME, "Escolha primeiro o aplicativo (botão Trocar).")
            return
        wg = self.load_wg()
        if not wg:
            return
        self.busy = True
        self._update_main_btn(hover=False)
        self._set(status="Conectando", ping="", hint="", tone="wait")
        threading.Thread(target=self._connect_worker, args=(wg,), daemon=True).start()

    def _connect_worker(self, wg):
        try:
            ensure_components(lambda m: self.after(0, lambda: self._set(hint=m)))
            fw_unblock()
            self.after(0, lambda: self._set(hint=""))
            self.core.start(wg, [Path(self.app_path).name], bool(self.test_var.get()))
            self.after(0, self._connect_ok)
        except Exception as e:
            self.after(0, self._connect_failed, str(e))

    def _connect_failed(self, msg):
        self.busy = False
        self._style_main(False)
        self._set(status="Erro ao conectar", hint="", tone="bad")
        messagebox.showerror(APP_NAME, msg)

    def _connect_ok(self):
        self.busy = False
        self.connected = True
        self._style_main(True)
        name = Path(self.app_path).name
        self._set(status="Conectado", ping="", tone="ok")
        if is_running(name):
            self._set(
                hint=f"O {name} já estava aberto: feche ele de vez e abra de novo para passar pela VPN."
            )
        else:
            self._set(hint=f"Agora é só abrir o {name}.")
        threading.Thread(target=self._monitor, daemon=True).start()

    def _monitor(self):
        while self.connected:
            time.sleep(4)
            if not self.connected:
                return
            if not self.core.alive():
                self.after(0, self._tunnel_died)
                return
            d = self.core.delay()
            txt = f"Ping do túnel · {d} ms" if d is not None else "Ping do túnel · sem resposta"
            self.after(0, lambda t=txt: self._set(ping=t))

    def _tunnel_died(self):
        if not self.connected:
            return
        self.connected = False
        self._style_main(False)
        if self.kill_var.get() and self.app_path:
            fw_block(self.app_path)
            self._set(
                status="Túnel caiu",
                ping="",
                tone="bad",
                hint="O app foi bloqueado. Clique em Conectar para reconectar e liberar.",
            )
        else:
            self._set(status="Túnel caiu", ping="", hint="", tone="bad")

    def disconnect(self):
        self.connected = False
        self.core.stop()
        fw_unblock()
        self._style_main(False)
        self._set(status="Desconectado", ping="", hint="", tone="idle")

    def open_app(self):
        if not self.app_path or not Path(self.app_path).exists():
            messagebox.showinfo(APP_NAME, "Escolha primeiro o aplicativo (botão Trocar).")
            return
        if not self.connected and not messagebox.askyesno(
            APP_NAME, "A VPN está desligada. Abrir mesmo assim?"
        ):
            return
        try:
            launch_app(self.app_path)
        except Exception as e:
            messagebox.showerror(APP_NAME, f"Não consegui abrir: {e}")

    def _build_tray_menu(self):
        return pystray.Menu(
            pystray.MenuItem(lambda _item: f"{APP_NAME} — {self._status_txt}", None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                f"Abrir {APP_NAME}",
                lambda _icon, _item: self.after(0, self.show_from_tray),
                default=True,
            ),
            pystray.MenuItem(
                lambda _item: "Desconectar" if self.connected else "Conectar",
                lambda _icon, _item: self.after(0, self.toggle),
                enabled=lambda _item: not self.busy,
            ),
            pystray.MenuItem(
                "Abrir aplicativo",
                lambda _icon, _item: self.after(0, self.open_app),
            ),
            pystray.MenuItem(
                "Abrir log",
                lambda _icon, _item: self.after(0, self.open_log),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                f"Sair de {APP_NAME}",
                lambda _icon, _item: self.after(0, self.quit_app),
            ),
        )

    def _init_tray(self):
        try:
            self._tray = pystray.Icon(
                APP_NAME,
                self._tray_img,
                f"{APP_NAME} — {self._status_txt}",
                menu=self._build_tray_menu(),
            )
            self._tray.run_detached()
        except Exception:
            self._tray = None

    def _update_tray(self):
        if self._tray is None:
            return
        try:
            self._tray.title = f"{APP_NAME} — {self._status_txt}"
            self._tray.update_menu()
        except Exception:
            pass

    def hide_to_tray(self):
        if self._tray is not None:
            self.withdraw()
        else:
            self.quit_app()

    def show_from_tray(self):
        self.deiconify()
        self.lift()
        self.focus_force()

    def quit_app(self):
        try:
            self.connected = False
            self.core.stop()
            fw_unblock()
            if self._tray is not None:
                try:
                    self._tray.stop()
                except Exception:
                    pass
                self._tray = None
        finally:
            self.destroy()

    def on_close(self):
        self.quit_app()


def main():
    if os.name != "nt":
        print("Este programa é só para Windows.")
        return
    if not is_admin():
        elevate()
    start_min = "--minimized" in sys.argv[1:]
    App(start_minimized=start_min).mainloop()


if __name__ == "__main__":
    main()
