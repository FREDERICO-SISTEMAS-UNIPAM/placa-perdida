#!/usr/bin/env python3
"""
Conector Automático Achou Placa Câmeras (Windows / Linux / Mini-Box ARM)
------------------------------------------------------------------------
- Escaneia o Wi-Fi local automaticamente em busca de câmeras IP (Leboss/iCSee,
  Intelbras, TP-Link Tapo, Hikvision, Yoosee, V380 e ONVIF genéricas).
- Abre um assistente visual amigável no navegador local (http://127.0.0.1:8780).
- Testa a câmera ao vivo mostrando a imagem antes de salvar.
- Cria um túnel HTTPS seguro (Cloudflare Tunnel) autenticado por token de 256 bits
  e sincroniza o cofre criptografado (AES-256-GCM) com https://www.achouplaca.com.br/cameras/.
"""
from __future__ import annotations

import asyncio
import base64
from datetime import datetime, timezone
from fractions import Fraction
import hashlib
import hmac
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from pathlib import Path
import platform
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
from typing import Any
from urllib.parse import parse_qs, quote, urlparse
import urllib.error
import urllib.request
import webbrowser

import av
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import cv2

APP_DIR = Path(__file__).resolve().parent
CONFIG_FILE = APP_DIR / "config_cliente.json"
FIREBASE_DEFAULT = "https://placa-perdida-63264-default-rtdb.firebaseio.com"
PORTAL_PUBLIC_URL = "https://www.achouplaca.com.br/cameras/"
WIZARD_PORT = int(os.environ.get("ACHOUPLACA_WIZARD_PORT", "8780"))
GATEWAY_PORT = int(os.environ.get("ACHOUPLACA_GATEWAY_PORT", "8781"))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("achouplaca.conector")


# ==============================================================================
# Criptografia Ponta-a-Ponta (compatível com WebCrypto de achouplaca.com.br)
# ==============================================================================

def compute_vault_key(email: str) -> str:
    norm = email.strip().lower()
    return hashlib.sha256(f"achouplaca-cam-v1:{norm}".encode("utf-8")).hexdigest()


def encrypt_vault(email: str, password: str, payload: dict[str, Any]) -> dict[str, Any]:
    norm = email.strip().lower()
    salt = os.urandom(16)
    iv = os.urandom(12)
    key = hashlib.pbkdf2_hmac("sha256", f"{norm}:{password}".encode("utf-8"), salt, 100000, dklen=32)
    ct = AESGCM(key).encrypt(iv, json.dumps(payload, ensure_ascii=False).encode("utf-8"), None)
    return {
        "v": 1,
        "salt_b64": base64.b64encode(salt).decode("ascii"),
        "iv_b64": base64.b64encode(iv).decode("ascii"),
        "ct_b64": base64.b64encode(ct).decode("ascii"),
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def encrypt_with_raw_key_b64(key_b64: str, payload: dict[str, Any]) -> dict[str, Any]:
    key = base64.b64decode(key_b64)
    iv = os.urandom(12)
    ct = AESGCM(key).encrypt(iv, json.dumps(payload, ensure_ascii=False).encode("utf-8"), None)
    return {
        "v": 1,
        "iv_b64": base64.b64encode(iv).decode("ascii"),
        "ct_b64": base64.b64encode(ct).decode("ascii"),
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def try_decrypt_vault(email: str, password: str, doc: dict[str, Any]) -> dict[str, Any] | None:
    try:
        norm = email.strip().lower()
        salt = base64.b64decode(doc["salt_b64"])
        iv = base64.b64decode(doc["iv_b64"])
        ct = base64.b64decode(doc["ct_b64"])
        key = hashlib.pbkdf2_hmac("sha256", f"{norm}:{password}".encode("utf-8"), salt, 100000, dklen=32)
        raw = AESGCM(key).decrypt(iv, ct, None)
        return json.loads(raw.decode("utf-8"))
    except Exception:
        return None


# ==============================================================================
# Descoberta Automática de Câmeras no Wi-Fi & Perfis Multi-Marca
# ==============================================================================

def get_local_lan_ip() -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except Exception:
        pass
    return None


async def _scan_lan_cameras_async() -> list[dict[str, Any]]:
    my_ip = get_local_lan_ip()
    if not my_ip or my_ip.count(".") != 3:
        return []
    prefix = ".".join(my_ip.split(".")[:3]) + "."
    stage1_ports = [554, 8554, 34567, 37777, 5000, 8800, 2020]
    stage2_ports = [8899, 8000, 80]
    sem = asyncio.Semaphore(64)

    async def probe(ip: str, port: int, timeout_s: float = 0.9) -> tuple[str, int] | None:
        if ip == my_ip:
            return None
        async with sem:
            try:
                _, w = await asyncio.wait_for(asyncio.open_connection(ip, port), timeout=timeout_s)
                w.close()
                try:
                    await w.wait_closed()
                except Exception:
                    pass
                return (ip, port)
            except Exception:
                return None

    s1_tasks = [probe(f"{prefix}{i}", p, 0.9) for i in range(2, 255) for p in stage1_ports]
    s1_results = await asyncio.gather(*s1_tasks)

    by_ip: dict[str, set[int]] = {}
    for item in s1_results:
        if item:
            by_ip.setdefault(item[0], set()).add(item[1])

    if by_ip:
        s2_tasks = [probe(ip, p, 1.0) for ip in by_ip for p in stage2_ports]
        for item in await asyncio.gather(*s2_tasks):
            if item:
                by_ip[item[0]].add(item[1])

    discovered: list[dict[str, Any]] = []
    for ip, ports in sorted(by_ip.items()):
        # Filtra apenas dispositivos que têm porta de stream/câmera real
        if not (ports & {554, 8554, 34567, 37777, 5000, 8800, 2020}):
            continue
        brand = "auto"
        hint = "Câmera IP Wi-Fi (RTSP)"
        if 34567 in ports:
            brand = "leboss_icsee"
            hint = "Leboss / iCSee / XMEye"
        elif 37777 in ports:
            brand = "intelbras_dahua"
            hint = "Intelbras / Mibo / Dahua"
        elif 2020 in ports:
            brand = "tplink_tapo"
            hint = "TP-Link Tapo"
        elif 8000 in ports:
            brand = "hikvision"
            hint = "Hikvision / HiLook"
        elif 5000 in ports and 554 in ports:
            brand = "yoosee"
            hint = "Yoosee / Jortan"
        elif 8800 in ports:
            brand = "v380"
            hint = "V380 / Positivo"

        rtsp_port = 554 if 554 in ports else (8554 if 8554 in ports else 554)
        discovered.append(
            {
                "ip": ip,
                "rtsp_port": rtsp_port,
                "open_ports": sorted(ports),
                "suggested_brand": brand,
                "brand_hint": hint,
            }
        )
    return discovered


def build_candidate_rtsp_pairs(
    brand: str, ip: str, port: int, username: str, password: str
) -> list[tuple[str, str]]:
    """Retorna pares (url_fluida_sd, url_alta_hd) em ordem de prioridade para a marca."""
    u_raw = username.strip() or "admin"
    p_raw = password
    u_enc = quote(u_raw, safe="")
    p_enc = quote(p_raw, safe="")
    auth = f"{u_enc}:{p_enc}@" if (u_raw or p_raw) else ""

    presets: dict[str, list[tuple[str, str]]] = {
        "leboss_icsee": [
            (
                f"rtsp://{ip}:{port}/user={u_raw}&password={p_raw}&channel=1&stream=1.sdp?",
                f"rtsp://{ip}:{port}/user={u_raw}&password={p_raw}&channel=1&stream=0.sdp?",
            ),
        ],
        "intelbras_dahua": [
            (
                f"rtsp://{auth}{ip}:{port}/cam/realmonitor?channel=1&subtype=1",
                f"rtsp://{auth}{ip}:{port}/cam/realmonitor?channel=1&subtype=0",
            ),
        ],
        "tplink_tapo": [
            (
                f"rtsp://{auth}{ip}:{port}/stream2",
                f"rtsp://{auth}{ip}:{port}/stream1",
            ),
        ],
        "hikvision": [
            (
                f"rtsp://{auth}{ip}:{port}/Streaming/Channels/102",
                f"rtsp://{auth}{ip}:{port}/Streaming/Channels/101",
            ),
        ],
        "yoosee": [
            (
                f"rtsp://{auth}{ip}:{port}/onvif2",
                f"rtsp://{auth}{ip}:{port}/onvif1",
            ),
        ],
        "v380": [
            (
                f"rtsp://{auth}{ip}:{port}/live/ch00_0",
                f"rtsp://{auth}{ip}:{port}/live/ch00_1",
            ),
            (
                f"rtsp://{auth}{ip}:{port}/live/ch0",
                f"rtsp://{auth}{ip}:{port}/live/ch0",
            ),
        ],
    }

    ordered: list[tuple[str, str]] = []
    if brand in presets:
        ordered.extend(presets[brand])
    for k, lst in presets.items():
        if k != brand:
            ordered.extend(lst)
    ordered.append((f"rtsp://{auth}{ip}:{port}/", f"rtsp://{auth}{ip}:{port}/"))
    return ordered


def probe_working_rtsp(
    brand: str, ip: str, port: int, username: str, password: str, custom_rtsp: str = ""
) -> tuple[bool, str, str, bytes | None, str]:
    """
    Testa conexão RTSP real e captura um snapshot JPEG de confirmação.
    Retorna: (ok, sd_url, hd_url, jpeg_bytes, msg_erro)
    """
    candidates = (
        [(custom_rtsp.strip(), custom_rtsp.strip())]
        if custom_rtsp.strip()
        else build_candidate_rtsp_pairs(brand, ip, port, username, password)
    )

    last_err = "Não foi possível abrir o vídeo RTSP da câmera. Verifique o IP, usuário e senha da câmera."
    for sd_url, hd_url in candidates:
        try:
            c = av.open(
                sd_url,
                options={"rtsp_transport": "tcp", "stimeout": "3500000", "rw_timeout": "3500000"},
            )
            if not c.streams.video:
                c.close()
                continue
            vs = c.streams.video[0]
            jpg_bytes: bytes | None = None
            for i, frame in enumerate(c.decode(vs)):
                if frame.key_frame or i >= 1:
                    bgr = frame.to_ndarray(format="bgr24")
                    ok, buf = cv2.imencode(".jpg", bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
                    if ok:
                        jpg_bytes = buf.tobytes()
                    break
            c.close()
            if jpg_bytes:
                return True, sd_url, hd_url, jpg_bytes, ""
        except Exception as exc:
            err_s = str(exc)
            if "401" in err_s or "Unauthorized" in err_s:
                last_err = "A câmera respondeu '401 Senha Incorreta'. Confira o usuário (geralmente admin) e a senha configurada no aplicativo da câmera."
            else:
                last_err = f"Sem resposta RTSP em {ip}:{port} ({err_s[:110]})"
    return False, "", "", None, last_err


# ==============================================================================
# Motor de Streaming & Túnel Criptografado
# ==============================================================================

class _SocketWriter:
    def __init__(self, wfile: Any) -> None:
        self._wfile = wfile

    def write(self, data: bytes) -> int:
        self._wfile.write(data)
        self._wfile.flush()
        return len(data)


class ClientCameraEngine:
    def __init__(self) -> None:
        self.cfg: dict[str, Any] = self._load_cfg()
        self.camera_connected = False
        self.last_raw_jpeg: bytes | None = None
        self.frame_cond = threading.Condition()
        self.frame_seq = 0
        self.live_viewers = 0
        self.current_tunnel_url = ""
        self.last_vault_sync = ""
        self._ptz_stop_timer: threading.Timer | None = None

        self._stop_stream = threading.Event()
        self._stream_thread: threading.Thread | None = None
        self._cloudflared_proc: subprocess.Popen[str] | None = None
        self._gateway_httpd: ThreadingHTTPServer | None = None

    def _load_cfg(self) -> dict[str, Any]:
        if CONFIG_FILE.exists():
            try:
                return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {}

    def save_cfg(self, new_cfg: dict[str, Any]) -> None:
        self.cfg = new_cfg
        CONFIG_FILE.write_text(json.dumps(new_cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    def is_configured(self) -> bool:
        has_account = bool(self.cfg.get("owner_email") and self.cfg.get("portal_password"))
        has_pair = bool(self.cfg.get("pair_channel_id") and self.cfg.get("pair_channel_key_b64"))
        return bool(self.cfg.get("sd_rtsp_url") and (has_account or has_pair))

    def start_all(self) -> None:
        self._start_gateway_server()
        self._start_tunnel_supervisor()
        if self.is_configured():
            self.restart_camera_reader()

    def restart_camera_reader(self) -> None:
        self._stop_stream.set()
        if self._stream_thread and self._stream_thread.is_alive():
            self._stream_thread.join(timeout=4)
        self._stop_stream.clear()
        if self.is_configured():
            self._stream_thread = threading.Thread(target=self._reader_loop, daemon=True)
            self._stream_thread.start()
            self.publish_vault()

    def _reader_loop(self) -> None:
        last_enc = 0.0
        while not self._stop_stream.is_set():
            sd_url = self.cfg.get("sd_rtsp_url", "")
            if not sd_url:
                break
            try:
                in_c = av.open(
                    sd_url,
                    options={"rtsp_transport": "tcp", "timeout": "5000000"},
                    timeout=(7.0, 5.5),
                )
                in_v = in_c.streams.video[0]
                self.camera_connected = True
                for frame in in_c.decode(in_v):
                    if self._stop_stream.is_set():
                        break
                    now = time.monotonic()
                    interval = 0.10 if self.live_viewers > 0 else 0.60
                    if (now - last_enc) < interval:
                        continue
                    last_enc = now
                    bgr = frame.to_ndarray(format="bgr24")
                    ok, buf = cv2.imencode(".jpg", bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
                    if ok:
                        with self.frame_cond:
                            self.last_raw_jpeg = buf.tobytes()
                            self.frame_seq += 1
                            self.frame_cond.notify_all()
                in_c.close()
            except Exception as exc:
                self.camera_connected = False
                if not self._stop_stream.is_set():
                    logger.warning("Reconectando câmera (%s)...", exc)
                    self._stop_stream.wait(3.0)

    def capture_hd_snapshot(self) -> bytes | None:
        hd_url = self.cfg.get("hd_rtsp_url") or self.cfg.get("sd_rtsp_url")
        if not hd_url:
            return self.last_raw_jpeg
        try:
            in_c = av.open(
                hd_url,
                options={"rtsp_transport": "tcp", "stimeout": "5000000", "rw_timeout": "5000000"},
            )
            in_v = in_c.streams.video[0]
            out: bytes | None = None
            for i, frame in enumerate(in_c.decode(in_v)):
                if frame.key_frame or i >= 1:
                    bgr = frame.to_ndarray(format="bgr24")
                    ok, buf = cv2.imencode(".jpg", bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
                    if ok:
                        out = buf.tobytes()
                    break
            in_c.close()
            return out or self.last_raw_jpeg
        except Exception:
            return self.last_raw_jpeg

    def control_ptz(self, body: dict[str, Any]) -> tuple[bool, str]:
        ip = str(self.cfg.get("cam_ip", "")).strip()
        if not ip:
            return False, "IP local da câmera não configurado para PTZ."
        action = str(body.get("action", "move")).lower().strip()
        vecs = {
            "left": (-0.6, 0.0), "right": (0.6, 0.0),
            "up": (0.0, 0.6), "down": (0.0, -0.6),
            "upleft": (-0.5, 0.5), "upright": (0.5, 0.5),
            "downleft": (-0.5, -0.5), "downright": (0.5, -0.5),
        }
        if self._ptz_stop_timer:
            self._ptz_stop_timer.cancel()
            self._ptz_stop_timer = None

        def send_onvif(inner_xml: str) -> bool:
            env = (
                '<?xml version="1.0" encoding="utf-8"?>'
                '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
                'xmlns:tptz="http://www.onvif.org/ver20/ptz/wsdl" '
                'xmlns:tt="http://www.onvif.org/ver10/schema">'
                f"<s:Body>{inner_xml}</s:Body></s:Envelope>"
            ).encode("utf-8")
            for p in (8899, 2020, 80, 5000):
                try:
                    req = urllib.request.Request(
                        f"http://{ip}:{p}/onvif/ptz_service",
                        data=env,
                        headers={"Content-Type": "application/soap+xml; charset=utf-8"},
                    )
                    urllib.request.urlopen(req, timeout=2.2).close()
                    return True
                except Exception:
                    continue
            return False

        if action == "stop":
            ok = send_onvif("<tptz:Stop><tptz:ProfileToken>000</tptz:ProfileToken><tptz:PanTilt>true</tptz:PanTilt><tptz:Zoom>true</tptz:Zoom></tptz:Stop>")
            return ok, "stopped"
        if action == "goto_preset":
            pr = re.sub(r"[^a-zA-Z0-9_-]", "", str(body.get("preset", "1"))) or "1"
            ok = send_onvif(f"<tptz:GotoPreset><tptz:ProfileToken>000</tptz:ProfileToken><tptz:PresetToken>{pr}</tptz:PresetToken></tptz:GotoPreset>")
            return ok, f"Posição {pr}"
        if action == "set_preset":
            pr = re.sub(r"[^a-zA-Z0-9_-]", "", str(body.get("preset", "1"))) or "1"
            ok = send_onvif(f"<tptz:SetPreset><tptz:ProfileToken>000</tptz:ProfileToken><tptz:PresetName>Pos_{pr}</tptz:PresetName><tptz:PresetToken>{pr}</tptz:PresetToken></tptz:SetPreset>")
            return ok, f"Posição {pr} salva!"
        vec = vecs.get(str(body.get("direction", "")).lower())
        if not vec:
            return False, "Direção inválida"
        vx = -vec[0] if body.get("invert_x") else vec[0]
        vy = -vec[1] if body.get("invert_y") else vec[1]
        dur = max(0.15, min(1.3, float(body.get("duration", 0.45) or 0.45)))
        ok = send_onvif(f'<tptz:ContinuousMove><tptz:ProfileToken>000</tptz:ProfileToken><tptz:Velocity><tt:PanTilt x="{vx:.2f}" y="{vy:.2f}"/></tptz:Velocity></tptz:ContinuousMove>')
        if ok:
            self._ptz_stop_timer = threading.Timer(dur, lambda: self.control_ptz({"action": "stop"}))
            self._ptz_stop_timer.daemon = True
            self._ptz_stop_timer.start()
        return ok, "moving" if ok else "Câmera não respondeu ao comando ONVIF PTZ."

    def verify_can_write_vault(self, email: str, password: str) -> tuple[bool, str]:
        """Impede sobrescrever a conta de outro usuário caso já exista com outra senha."""
        fb = self.cfg.get("firebase_url", FIREBASE_DEFAULT).rstrip("/")
        vk = compute_vault_key(email)
        try:
            with urllib.request.urlopen(f"{fb}/cameras_vault/{vk}.json", timeout=10) as r:
                doc = json.loads(r.read().decode("utf-8"))
            if doc and isinstance(doc, dict) and doc.get("ct_b64"):
                unlocked = try_decrypt_vault(email, password, doc)
                if unlocked is None:
                    return (
                        False,
                        "Já existe uma câmera cadastrada para este e-mail com outra senha! Digite a mesma senha já cadastrada no site.",
                    )
        except Exception:
            pass
        return True, ""

    def publish_vault(self) -> bool:
        if not self.is_configured():
            return False
        fb = self.cfg.get("firebase_url", FIREBASE_DEFAULT).rstrip("/")

        # Modo 1: Pareado remotamente via Código de 6 Dígitos (sem exigir e-mail/senha em casa!)
        if self.cfg.get("pair_channel_id") and self.cfg.get("pair_channel_key_b64"):
            ch_id = self.cfg["pair_channel_id"]
            ch_key = self.cfg["pair_channel_key_b64"]
            enc_pair = encrypt_with_raw_key_b64(
                ch_key,
                {
                    "tunnel_url": self.current_tunnel_url,
                    "stream_token": self.cfg["stream_token"],
                    "heartbeat_epoch": int(time.time()),
                },
            )
            try:
                req = urllib.request.Request(
                    f"{fb}/cameras_paired_streams/{ch_id}.json",
                    data=json.dumps(enc_pair).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="PUT",
                )
                with urllib.request.urlopen(req, timeout=12) as resp:
                    if resp.status in (200, 201, 204):
                        self.last_vault_sync = datetime.now().strftime("%H:%M:%S")
                        if not (self.cfg.get("owner_email") and self.cfg.get("portal_password")):
                            return True
            except Exception as exc:
                logger.warning("Erro ao publicar canal pareado: %s", exc)

        if not (self.cfg.get("owner_email") and self.cfg.get("portal_password")):
            return False

        email = self.cfg["owner_email"].strip().lower()
        pwd = self.cfg["portal_password"]
        fb = self.cfg.get("firebase_url", FIREBASE_DEFAULT).rstrip("/")
        vk = compute_vault_key(email)

        # Preserva gravações existentes caso já haja no cofre
        existing_recordings: list[dict[str, Any]] = []
        try:
            with urllib.request.urlopen(f"{fb}/cameras_vault/{vk}.json", timeout=8) as r:
                old_doc = json.loads(r.read().decode("utf-8"))
            if old_doc and isinstance(old_doc, dict) and old_doc.get("ct_b64"):
                old_plain = try_decrypt_vault(email, pwd, old_doc)
                if old_plain and isinstance(old_plain.get("recordings"), list):
                    existing_recordings = old_plain["recordings"]
        except Exception:
            pass

        payload = {
            "owner_email": email,
            "camera_name": self.cfg.get("camera_name", "Minha Câmera Residencial"),
            "tunnel_url": self.current_tunnel_url,
            "stream_token": self.cfg["stream_token"],
            "drive_folder_url": self.cfg.get("drive_folder_url") or "https://drive.google.com",
            "recordings": existing_recordings,
            "heartbeat_epoch": int(time.time()),
        }
        enc = encrypt_vault(email, pwd, payload)
        try:
            req = urllib.request.Request(
                f"{fb}/cameras_vault/{vk}.json",
                data=json.dumps(enc).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="PUT",
            )
            with urllib.request.urlopen(req, timeout=12) as resp:
                if resp.status in (200, 201, 204):
                    self.last_vault_sync = datetime.now().strftime("%H:%M:%S")
                    return True
        except Exception as exc:
            logger.warning("Erro ao publicar cofre na nuvem: %s", exc)
        return False

    def _find_cloudflared(self) -> Path | None:
        exe_name = "cloudflared.exe" if platform.system().lower().startswith("win") else "cloudflared"
        candidates = [APP_DIR / exe_name, APP_DIR / "bin" / exe_name]
        for c in candidates:
            if c.exists():
                return c
        return None

    def _start_tunnel_supervisor(self) -> None:
        def _loop() -> None:
            rgx = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")
            while True:
                cf_bin = self._find_cloudflared()
                if not cf_bin:
                    time.sleep(5)
                    continue
                try:
                    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                    self._cloudflared_proc = subprocess.Popen(
                        [
                            str(cf_bin),
                            "tunnel",
                            "--no-autoupdate",
                            "--url",
                            f"http://127.0.0.1:{GATEWAY_PORT}",
                        ],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        bufsize=1,
                        creationflags=creationflags,
                    )
                    assert self._cloudflared_proc.stdout is not None
                    for line in self._cloudflared_proc.stdout:
                        m = rgx.search(line)
                        if m:
                            url = m.group(0)
                            if url != self.current_tunnel_url:
                                self.current_tunnel_url = url
                                logger.info("Túnel seguro ativo: %s", url)
                                self.publish_vault()
                    self._cloudflared_proc.wait(timeout=3)
                except Exception as exc:
                    logger.warning("Reiniciando túnel (%s)...", exc)
                time.sleep(4)

        def _heartbeat() -> None:
            fails = 0
            while True:
                time.sleep(50)
                if self.current_tunnel_url:
                    try:
                        with urllib.request.urlopen(f"{self.current_tunnel_url}/health", timeout=7) as r:
                            if r.status == 200:
                                fails = 0
                            else:
                                fails += 1
                    except Exception:
                        fails += 1
                    if fails >= 2 and self._cloudflared_proc and self._cloudflared_proc.poll() is None:
                        fails = 0
                        self.current_tunnel_url = ""
                        try:
                            self._cloudflared_proc.terminate()
                        except Exception:
                            pass
                        continue
                if self.is_configured() and self.current_tunnel_url:
                    self.publish_vault()

        threading.Thread(target=_loop, daemon=True).start()
        threading.Thread(target=_heartbeat, daemon=True).start()

    def _start_gateway_server(self) -> None:
        engine = self

        class GatewayHandler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:
                return

            def _cors(self) -> None:
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
                self.send_header("Cache-Control", "no-store")

            def _auth_ok(self, qs: dict[str, list[str]]) -> bool:
                expected = str(engine.cfg.get("stream_token", ""))
                if not expected:
                    return False
                tok = qs.get("token", [""])[0].strip()
                return bool(tok) and hmac.compare_digest(tok, expected)

            def _json(self, obj: dict[str, Any], st: int = 200) -> None:
                raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(st)
                self._cors()
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_OPTIONS(self) -> None:
                self.send_response(204)
                self._cors()
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_GET(self) -> None:
                parsed = urlparse(self.path)
                if parsed.path == "/health":
                    self._json({"ok": True})
                    return
                qs = parse_qs(parsed.query)
                if not self._auth_ok(qs):
                    self._json({"ok": False, "error": "unauthorized"}, 401)
                    return

                if parsed.path == "/api/ping":
                    self._json(
                        {
                            "ok": True,
                            "recorder": {
                                "camera_connected": engine.camera_connected,
                                "is_recording": False,
                                "video_quality": "hd",
                                "last_detection": "Transmissão Ao Vivo ativa",
                            },
                            "uploader": {"uploaded_count": 0, "pending_count": 0},
                            "recordings": [],
                        }
                    )
                elif parsed.path in ("/api/snapshot.jpg", "/api/hd.jpg"):
                    jpg = (
                        engine.capture_hd_snapshot()
                        if parsed.path == "/api/hd.jpg"
                        else engine.last_raw_jpeg
                    ) or b""
                    self.send_response(200 if jpg else 204)
                    self._cors()
                    self.send_header("Content-Type", "image/jpeg")
                    self.send_header("Content-Length", str(len(jpg)))
                    self.end_headers()
                    if jpg:
                        self.wfile.write(jpg)
                elif parsed.path == "/api/live.mjpeg":
                    self.send_response(200)
                    self._cors()
                    self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    engine.live_viewers += 1
                    seq = -1
                    try:
                        while True:
                            with engine.frame_cond:
                                if engine.frame_seq == seq:
                                    engine.frame_cond.wait(timeout=1.0)
                                seq = engine.frame_seq
                                jpg = engine.last_raw_jpeg
                            if not jpg:
                                continue
                            self.wfile.write(
                                b"--frame\r\nContent-Type: image/jpeg\r\n"
                                + f"Content-Length: {len(jpg)}\r\n\r\n".encode("ascii")
                                + jpg
                                + b"\r\n"
                            )
                            self.wfile.flush()
                    except OSError:
                        pass
                    finally:
                        engine.live_viewers = max(0, engine.live_viewers - 1)
                elif parsed.path == "/api/live_audio.mp4":
                    sd_url = engine.cfg.get("sd_rtsp_url", "")
                    in_c = out_c = None
                    try:
                        in_c = av.open(
                            sd_url,
                            options={"rtsp_transport": "tcp", "timeout": "5000000"},
                            timeout=(6.0, 5.0),
                        )
                        in_v = in_c.streams.video[0]
                        in_a = in_c.streams.audio[0] if in_c.streams.audio else None
                        self.send_response(200)
                        self._cors()
                        self.send_header("Content-Type", "video/mp4")
                        self.send_header("Connection", "close")
                        self.end_headers()
                        out_c = av.open(
                            _SocketWriter(self.wfile),
                            mode="w",
                            format="mp4",
                            options={"movflags": "frag_keyframe+empty_moov+default_base_moof"},
                        )
                        ov = out_c.add_stream("libx264", rate=12)
                        ov.codec_context.width = 640
                        ov.codec_context.height = 480
                        ov.codec_context.pix_fmt = "yuv420p"
                        ov.codec_context.time_base = Fraction(1, 12)
                        ov.codec_context.options = {"preset": "ultrafast", "tune": "zerolatency", "crf": "27", "g": "12"}
                        oa = resamp = None
                        if in_a:
                            oa = out_c.add_stream("aac", rate=16000)
                            oa.codec_context.layout = "mono"
                            oa.codec_context.time_base = Fraction(1, 16000)
                            resamp = av.AudioResampler(format="fltp", layout="mono", rate=16000)
                        idx = 0
                        a_samples = 0
                        for pkt in in_c.demux([in_v] + ([in_a] if in_a else [])):
                            if pkt.dts is None:
                                continue
                            if pkt.stream == in_v:
                                for f in pkt.decode():
                                    yf = f.reformat(width=640, height=480, format="yuv420p")
                                    yf.pts = idx
                                    idx += 1
                                    for op in ov.encode(yf):
                                        out_c.mux(op)
                            elif oa and resamp and pkt.stream == in_a and idx > 0:
                                for af in pkt.decode():
                                    af.pts = None
                                    for rf in resamp.resample(af):
                                        rf.pts = a_samples
                                        a_samples += rf.samples
                                        for ap in oa.encode(rf):
                                            out_c.mux(ap)
                    except Exception:
                        pass
                    finally:
                        for c in (out_c, in_c):
                            if c:
                                try:
                                    c.close()
                                except Exception:
                                    pass
                else:
                    self._json({"ok": False}, 404)

            def do_POST(self) -> None:
                parsed = urlparse(self.path)
                qs = parse_qs(parsed.query)
                if not self._auth_ok(qs):
                    self._json({"ok": False}, 401)
                    return
                length = int(self.headers.get("Content-Length", "0") or "0")
                body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}
                if parsed.path == "/api/change-password":
                    np = str(body.get("new_password", "")).strip()
                    if len(np) < 6:
                        self._json({"ok": False, "error": "Senha curta"}, 400)
                        return
                    engine.cfg["portal_password"] = np
                    engine.save_cfg(engine.cfg)
                    engine.publish_vault()
                    self._json({"ok": True})
                elif parsed.path == "/api/ptz":
                    ok, msg = engine.control_ptz(body)
                    self._json({"ok": ok, "message": msg}, 200 if ok else 400)
                else:
                    self._json({"ok": True, "message": "Comando recebido!"})

        self._gateway_httpd = ThreadingHTTPServer(("127.0.0.1", GATEWAY_PORT), GatewayHandler)
        threading.Thread(target=self._gateway_httpd.serve_forever, daemon=True).start()


# ==============================================================================
# Assistente Visual Local (http://127.0.0.1:8780) para Leigos
# ==============================================================================

WIZARD_HTML = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Conector Automático de Câmera • Achou Placa</title>
  <style>
    :root { --bg:#070d19; --card:#111a2e; --border:#263452; --text:#f8fafc; --muted:#94a3b8; --green:#10b981; --blue:#3b82f6; }
    * { box-sizing:border-box; }
    body { margin:0; padding:24px 14px; font-family:system-ui,-apple-system,sans-serif; background:var(--bg); color:var(--text); }
    .wrap { max-width:740px; margin:0 auto; }
    .card { background:var(--card); border:1px solid var(--border); border-radius:16px; padding:22px; margin-bottom:18px; }
    h1 { margin:0 0 6px 0; font-size:1.4rem; }
    h2 { margin:0 0 12px 0; font-size:1.08rem; color:#6ee7b7; }
    .sub { color:var(--muted); font-size:0.9rem; margin-bottom:18px; }
    .btn { background:var(--blue); color:#fff; border:none; border-radius:10px; padding:11px 16px; font-weight:700; cursor:pointer; font-size:0.9rem; text-decoration:none; display:inline-block; }
    .btn-green { background:var(--green); color:#042f2e; }
    .btn:disabled { opacity:0.55; cursor:wait; }
    .row { display:grid; grid-template-columns:1fr 1fr; gap:12px; margin-bottom:12px; }
    @media (max-width:600px) { .row { grid-template-columns:1fr; } }
    label { display:block; font-size:0.8rem; color:var(--muted); font-weight:600; margin-bottom:5px; }
    input, select { width:100%; padding:10px 12px; border-radius:9px; border:1px solid var(--border); background:#09101f; color:var(--text); font-size:0.92rem; }
    .cam-found { display:flex; align-items:center; justify-content:space-between; background:#09101f; border:1px solid var(--border); padding:10px 12px; border-radius:10px; margin-top:8px; }
    .msg { padding:11px 13px; border-radius:10px; font-size:0.86rem; margin-top:12px; display:none; line-height:1.45; }
    .err { background:rgba(239,68,68,0.16); border:1px solid #ef4444; color:#fecaca; }
    .ok { background:rgba(16,185,129,0.16); border:1px solid #10b981; color:#a7f3d0; }
    #previewImg { width:100%; max-height:360px; object-fit:contain; border-radius:10px; margin-top:12px; display:none; background:#000; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="card">
      <h1>📷 Conector Automático — Achou Placa Câmeras</h1>
      <div class="sub">Conecte a câmera Wi-Fi da sua casa em 2 passos para assistir pelo celular em <b>www.achouplaca.com.br/cameras</b></div>
      <div id="statusTop" class="msg ok" style="display:block;">Verificando status atual...</div>
    </div>

    <div class="card">
      <h2>Passo 1 — Localizar sua Câmera no Wi-Fi</h2>
      <button id="btnScan" class="btn" onclick="scanWifi()">🔍 Procurar Câmeras no meu Wi-Fi Automaticamente</button>
      <div id="scanResults" style="margin-top:10px;"></div>

      <div class="row" style="margin-top:14px;">
        <div>
          <label>Marca / Aplicativo da Câmera</label>
          <select id="brand">
            <option value="auto">Detectar Automaticamente (Recomendado)</option>
            <option value="leboss_icsee">Leboss / iCSee / XMEye</option>
            <option value="intelbras_dahua">Intelbras / Mibo / Dahua</option>
            <option value="tplink_tapo">TP-Link Tapo (C200 / C310 / etc.)</option>
            <option value="hikvision">Hikvision / HiLook</option>
            <option value="yoosee">Yoosee / Jortan</option>
            <option value="v380">V380 / Positivo / Outra</option>
          </select>
        </div>
        <div>
          <label>IP da Câmera no Wi-Fi</label>
          <input id="camIp" type="text" placeholder="Ex: 192.168.1.15" />
        </div>
      </div>

      <div class="row">
        <div>
          <label>Usuário da Câmera (padrão: admin)</label>
          <input id="camUser" type="text" value="admin" />
        </div>
        <div>
          <label>Senha da Câmera (Leboss/iCSee costuma ser em branco)</label>
          <input id="camPass" type="password" placeholder="Deixe vazio se não tiver senha" />
        </div>
      </div>

      <button id="btnTest" class="btn" onclick="testCamera()">▶ Testar Imagem da Câmera</button>
      <div id="testMsg" class="msg"></div>
      <img id="previewImg" alt="Prévia da câmera" />
    </div>

    <div class="card">
      <h2>Passo 2 — Vincular ao Celular (Código Rápido de 6 Dígitos OU E-mail)</h2>
      <div style="background:rgba(16,185,129,0.1);border:1px solid rgba(16,185,129,0.35);padding:12px;border-radius:10px;margin-bottom:14px;">
        <label style="color:#6ee7b7;font-size:0.86rem;">📲 Opção A — Já cadastrou pelo celular na rua? Digite só o Código de 6 Dígitos:</label>
        <input id="pairCode" type="text" maxlength="7" placeholder="Ex: 482915 (deixe em branco se preferir usar E-mail e Senha abaixo)" style="margin-top:4px;font-weight:700;letter-spacing:2px;" />
      </div>
      <div style="font-size:0.8rem;color:var(--muted);margin-bottom:10px;">Ou Opção B — Cadastrar direto por aqui com E-mail Google e Senha:</div>
      <div class="row">
        <div>
          <label>Seu E-mail Google (@gmail.com)</label>
          <input id="ownerEmail" type="email" placeholder="seuemail@gmail.com" />
        </div>
        <div>
          <label>Crie uma Senha Privada para entrar no Site</label>
          <input id="portalPass" type="password" placeholder="Mínimo 6 caracteres (não use a senha do Gmail)" />
        </div>
      </div>
      <div class="row">
        <div>
          <label>Nome do Local da Câmera</label>
          <input id="camName" type="text" value="Câmera da Minha Casa" />
        </div>
        <div>
          <label>Link da Pasta Google Drive (opcional)</label>
          <input id="driveUrl" type="url" placeholder="https://drive.google.com/drive/folders/..." />
        </div>
      </div>

      <button id="btnSave" class="btn btn-green" style="width:100%;padding:14px;font-size:1rem;" onclick="saveAndPublish()">
        🚀 Ativar e Vincular Minha Câmera ao Achou Placa
      </button>
      <div id="saveMsg" class="msg"></div>
    </div>
  </div>

  <script>
    let testedSdUrl = '';
    let testedHdUrl = '';

    async function loadCurrent() {
      const r = await fetch('/api/wizard-status');
      const d = await r.json();
      const box = document.getElementById('statusTop');
      if (d.configured) {
        const portalLink = `https://www.achouplaca.com.br/cameras/?email=${encodeURIComponent(d.owner_email)}`;
        box.className = 'msg ok';
        box.innerHTML = `✅ <b>Conector Ativo!</b> Câmera: <b>${d.camera_name}</b> (${d.camera_connected ? 'Online' : 'Reconectando'})<br/>` +
          `Túnel HTTPS: <code>${d.tunnel_url || 'Iniciando...'}</code><br/>` +
          `👉 Acesse pelo celular: <a href="${portalLink}" target="_blank" style="color:#6ee7b7;font-weight:700;">${portalLink}</a>`;
        document.getElementById('camIp').value = d.cam_ip || '';
        document.getElementById('camUser').value = d.cam_user || 'admin';
        document.getElementById('ownerEmail').value = d.owner_email || '';
        document.getElementById('camName').value = d.camera_name || 'Câmera da Minha Casa';
        document.getElementById('driveUrl').value = d.drive_folder_url || '';
      } else {
        box.className = 'msg ok';
        box.textContent = '👋 Bem-vindo! Clique em "Procurar Câmeras no meu Wi-Fi" abaixo para começar.';
      }
    }

    async function scanWifi() {
      const btn = document.getElementById('btnScan');
      const out = document.getElementById('scanResults');
      btn.disabled = true;
      btn.textContent = 'Vasculhando seu Wi-Fi (aguarde ~4s)...';
      out.innerHTML = '';
      try {
        const r = await fetch('/api/scan-wifi');
        const d = await r.json();
        if (!d.cameras || d.cameras.length === 0) {
          out.innerHTML = '<div class="msg err" style="display:block;">Nenhuma câmera encontrada automaticamente. Digite o IP da câmera manualmente abaixo (você pode ver o IP nas configurações do app da câmera).</div>';
        } else {
          out.innerHTML = d.cameras.map(c =>
            `<div class="cam-found">
              <div><b>${c.ip}</b> — <span style="color:#6ee7b7;">${c.brand_hint}</span> <small style="color:var(--muted)">(portas ${c.open_ports.join(', ')})</small></div>
              <button class="btn btn-green" style="padding:6px 12px;font-size:0.8rem;" onclick="selectCam('${c.ip}', '${c.suggested_brand}')">Selecionar</button>
            </div>`
          ).join('');
          selectCam(d.cameras[0].ip, d.cameras[0].suggested_brand);
        }
      } finally {
        btn.disabled = false;
        btn.textContent = '🔍 Procurar Câmeras no meu Wi-Fi Automaticamente';
      }
    }

    function selectCam(ip, brand) {
      document.getElementById('camIp').value = ip;
      document.getElementById('brand').value = brand || 'auto';
    }

    async function testCamera() {
      const btn = document.getElementById('btnTest');
      const msg = document.getElementById('testMsg');
      const img = document.getElementById('previewImg');
      btn.disabled = true;
      btn.textContent = 'Conectando na câmera...';
      msg.style.display = 'none';
      img.style.display = 'none';
      try {
        const r = await fetch('/api/test-camera', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            brand: document.getElementById('brand').value,
            ip: document.getElementById('camIp').value,
            username: document.getElementById('camUser').value,
            password: document.getElementById('camPass').value
          })
        });
        const d = await r.json();
        msg.style.display = 'block';
        if (d.ok) {
          testedSdUrl = d.sd_url;
          testedHdUrl = d.hd_url;
          msg.className = 'msg ok';
          msg.textContent = '✅ Câmera conectada com sucesso! Confira a imagem ao vivo abaixo e preencha o Passo 2:';
          img.src = 'data:image/jpeg;base64,' + d.preview_b64;
          img.style.display = 'block';
        } else {
          msg.className = 'msg err';
          msg.textContent = '❌ ' + (d.error || 'Falha ao conectar na câmera.');
        }
      } finally {
        btn.disabled = false;
        btn.textContent = '▶ Testar Imagem da Câmera';
      }
    }

    async function saveAndPublish() {
      const btn = document.getElementById('btnSave');
      const msg = document.getElementById('saveMsg');
      btn.disabled = true;
      msg.style.display = 'none';
      try {
        const r = await fetch('/api/save-config', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            brand: document.getElementById('brand').value,
            ip: document.getElementById('camIp').value,
            username: document.getElementById('camUser').value,
            cam_password: document.getElementById('camPass').value,
            sd_url: testedSdUrl,
            hd_url: testedHdUrl,
            pair_code: document.getElementById('pairCode').value,
            owner_email: document.getElementById('ownerEmail').value,
            portal_password: document.getElementById('portalPass').value,
            camera_name: document.getElementById('camName').value,
            drive_folder_url: document.getElementById('driveUrl').value
          })
        });
        const d = await r.json();
        msg.style.display = 'block';
        if (d.ok) {
          msg.className = 'msg ok';
          msg.innerHTML = `🎉 <b>Tudo pronto e criptografado na nuvem!</b><br/>` +
            `Abra agora no seu celular ou computador: <a href="${d.portal_link}" target="_blank" style="color:#6ee7b7;font-weight:700;">${d.portal_link}</a>`;
          loadCurrent();
        } else {
          msg.className = 'msg err';
          msg.textContent = '❌ ' + (d.error || 'Erro ao salvar.');
        }
      } finally {
        btn.disabled = false;
      }
    }

    setInterval(loadCurrent, 6000);
    loadCurrent();
  </script>
</body>
</html>
"""


def run_wizard_server(engine: ClientCameraEngine) -> ThreadingHTTPServer:
    class WizardHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _json(self, obj: dict[str, Any], st: int = 200) -> None:
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(st)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            if self.path == "/" or self.path.startswith("/index.html"):
                body = WIZARD_HTML.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path.startswith("/api/wizard-status"):
                self._json(
                    {
                        "configured": engine.is_configured(),
                        "camera_connected": engine.camera_connected,
                        "tunnel_url": engine.current_tunnel_url,
                        "cam_ip": engine.cfg.get("cam_ip", ""),
                        "cam_user": engine.cfg.get("cam_user", "admin"),
                        "owner_email": engine.cfg.get("owner_email", ""),
                        "camera_name": engine.cfg.get("camera_name", "Câmera da Minha Casa"),
                        "drive_folder_url": engine.cfg.get("drive_folder_url", ""),
                    }
                )
            elif self.path.startswith("/api/scan-wifi"):
                cams = asyncio.run(_scan_lan_cameras_async())
                self._json({"ok": True, "cameras": cams})
            else:
                self.send_error(404)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0") or "0")
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}

            if self.path == "/api/test-camera":
                ip = str(body.get("ip", "")).strip()
                if not ip:
                    self._json({"ok": False, "error": "Informe o IP da câmera ou clique em Procurar no Wi-Fi."})
                    return
                ok, sd, hd, jpg, err = probe_working_rtsp(
                    brand=str(body.get("brand", "auto")),
                    ip=ip,
                    port=554,
                    username=str(body.get("username", "admin")),
                    password=str(body.get("password", "")),
                )
                if ok and jpg:
                    self._json(
                        {
                            "ok": True,
                            "sd_url": sd,
                            "hd_url": hd,
                            "preview_b64": base64.b64encode(jpg).decode("ascii"),
                        }
                    )
                else:
                    self._json({"ok": False, "error": err})

            elif self.path == "/api/save-config":
                pair_code = re.sub(r"\D", "", str(body.get("pair_code", "")))
                email = str(body.get("owner_email", "")).strip().lower()
                pwd = str(body.get("portal_password", "")).strip()
                ip = str(body.get("ip", "")).strip()

                sd_url = str(body.get("sd_url", "")).strip()
                hd_url = str(body.get("hd_url", "")).strip()
                if not sd_url:
                    ok, sd_url, hd_url, _, err = probe_working_rtsp(
                        brand=str(body.get("brand", "auto")),
                        ip=ip,
                        port=554,
                        username=str(body.get("username", "admin")),
                        password=str(body.get("cam_password", "")),
                    )
                    if not ok:
                        self._json({"ok": False, "error": err})
                        return

                pair_ch_id = ""
                pair_ch_key = ""
                cam_name_final = str(body.get("camera_name", "Minha Câmera")).strip() or "Minha Câmera"

                if pair_code:
                    if len(pair_code) != 6:
                        self._json({"ok": False, "error": "O código de pareamento deve ter 6 dígitos."})
                        return
                    try:
                        with urllib.request.urlopen(
                            f"{FIREBASE_DEFAULT}/cameras_pairing/{pair_code}.json", timeout=10
                        ) as r:
                            pdoc = json.loads(r.read().decode("utf-8"))
                        if not pdoc or not pdoc.get("channel_id") or not pdoc.get("channel_key_b64"):
                            self._json({"ok": False, "error": "Código de 6 dígitos inválido ou não encontrado."})
                            return
                        pair_ch_id = str(pdoc["channel_id"])
                        pair_ch_key = str(pdoc["channel_key_b64"])
                        cam_name_final = str(pdoc.get("camera_name") or cam_name_final)
                    except Exception as exc:
                        self._json({"ok": False, "error": f"Falha ao validar código na nuvem: {exc}"})
                        return
                else:
                    if "@" not in email:
                        self._json({"ok": False, "error": "Informe o Código de 6 Dígitos OU um e-mail Google válido."})
                        return
                    if len(pwd) < 6:
                        self._json({"ok": False, "error": "A senha privada do site deve ter pelo menos 6 caracteres."})
                        return
                    can_write, reason = engine.verify_can_write_vault(email, pwd)
                    if not can_write:
                        self._json({"ok": False, "error": reason})
                        return

                new_cfg = {
                    "cam_ip": ip,
                    "cam_user": str(body.get("username", "admin")).strip(),
                    "sd_rtsp_url": sd_url,
                    "hd_rtsp_url": hd_url or sd_url,
                    "pair_channel_id": pair_ch_id,
                    "pair_channel_key_b64": pair_ch_key,
                    "owner_email": email,
                    "portal_password": pwd,
                    "camera_name": cam_name_final,
                    "drive_folder_url": str(body.get("drive_folder_url", "")).strip(),
                    "stream_token": engine.cfg.get("stream_token") or secrets.token_hex(32),
                    "firebase_url": FIREBASE_DEFAULT,
                }
                engine.save_cfg(new_cfg)
                engine.restart_camera_reader()
                link = f"{PORTAL_PUBLIC_URL}?email={quote(email)}" if email else PORTAL_PUBLIC_URL
                self._json({"ok": True, "portal_link": link})
            else:
                self.send_error(404)

    srv = ThreadingHTTPServer(("127.0.0.1", WIZARD_PORT), WizardHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def main() -> None:
    headless = "--background" in sys.argv
    engine = ClientCameraEngine()
    engine.start_all()
    run_wizard_server(engine)

    wizard_url = f"http://127.0.0.1:{WIZARD_PORT}"
    logger.info("Assistente Achou Placa Câmeras ativo em %s", wizard_url)
    if not headless or not engine.is_configured():
        try:
            webbrowser.open(wizard_url)
        except Exception:
            pass

    try:
        while True:
            time.sleep(2)
    except KeyboardInterrupt:
        logger.info("Encerrando conector.")


if __name__ == "__main__":
    main()
