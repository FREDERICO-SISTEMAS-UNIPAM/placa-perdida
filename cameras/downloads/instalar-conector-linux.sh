#!/usr/bin/env bash
set -euo pipefail

echo "===================================================================="
echo "  ACHOU PLACA CÂMERAS — INSTALADOR AUTOMÁTICO (LINUX / MINI-BOX)"
echo "===================================================================="

APPDIR="$HOME/.local/share/achouplaca-camera"
mkdir -p "$APPDIR/bin"
cd "$APPDIR"

ARCH="$(uname -m)"
case "$ARCH" in
  x86_64|amd64) CF_ARCH="amd64" ;;
  aarch64|arm64) CF_ARCH="arm64" ;;
  armv7*|armhf) CF_ARCH="arm" ;;
  *) echo "Arquitetura não suportada: $ARCH"; exit 1 ;;
esac

if [[ ! -x "$APPDIR/bin/cloudflared" ]]; then
  echo "[1/4] Baixando conector seguro Cloudflare Tunnel ($CF_ARCH)..."
  curl -fsSL -o "$APPDIR/bin/cloudflared" \
    "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-${CF_ARCH}"
  chmod +x "$APPDIR/bin/cloudflared"
fi

export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
  echo "[2/4] Instalando gerenciador Python isolado (uv)..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
fi

echo "[3/4] Baixando assistente Achou Placa Câmeras..."
curl -fsSL -o "$APPDIR/conector_achouplaca.py" \
  "https://www.achouplaca.com.br/cameras/downloads/conector_achouplaca.py"

echo "[4/4] Configurando ambiente Python 3.12 e criptografia AES-256..."
if [[ ! -d "$APPDIR/.venv" ]]; then
  uv venv --python 3.12 "$APPDIR/.venv"
fi
uv pip install --python "$APPDIR/.venv/bin/python" av cryptography opencv-python-headless

UNIT_DIR="$HOME/.config/systemd/user"
mkdir -p "$UNIT_DIR"
cat > "$UNIT_DIR/achouplaca-camera.service" <<EOF
[Unit]
Description=Conector Achou Placa Cameras (Wi-Fi RTSP -> Cloudflare Tunnel)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=$APPDIR
ExecStart="$APPDIR/.venv/bin/python" "$APPDIR/conector_achouplaca.py" --background
Restart=always
RestartSec=5
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=default.target
EOF

if command -v systemctl >/dev/null 2>&1 && systemctl --user daemon-reload >/dev/null 2>&1; then
  systemctl --user enable --now achouplaca-camera.service
else
  nohup "$APPDIR/.venv/bin/python" "$APPDIR/conector_achouplaca.py" --background >/dev/null 2>&1 &
fi

sleep 2
if command -v xdg-open >/dev/null 2>&1 && [[ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]]; then
  nohup xdg-open "http://127.0.0.1:8780" >/dev/null 2>&1 &
fi

echo ""
echo "===================================================================="
echo "  SUCESSO! Conector instalado e ativo em segundo plano!"
echo "  Abra no navegador deste aparelho para concluir em 2 cliques:"
echo "  👉 http://127.0.0.1:8780"
echo "===================================================================="
