#!/usr/bin/env bash
# Instala el agente Felpudo en una Raspberry Pi con Raspberry Pi OS Bookworm (Lite).
# Uso (en la Pi, dentro de la carpeta edge_pi copiada):  sudo ./instalar.sh
# No borra nada del sistema anterior: solo deshabilita felpudoserver.service si existe.
set -euo pipefail

if [[ $EUID -ne 0 ]]; then echo "Ejecuta con sudo: sudo ./instalar.sh"; exit 1; fi
ORIGEN="$(cd "$(dirname "$0")" && pwd)"
USUARIO="${SUDO_USER:-pi}"

echo "==> Paquetes del sistema"
apt-get update
apt-get install -y --no-install-recommends \
  python3 python3-pygame python3-opencv python3-numpy python3-websockets \
  python3-serial python3-smbus2 espeak-ng fonts-dejavu-core alsa-utils

echo "==> Habilitando I2C (batería UPS)"
command -v raspi-config >/dev/null && raspi-config nonint do_i2c 0 || true

echo "==> Copiando agente a /opt/felpudo-pi"
mkdir -p /opt/felpudo-pi /var/cache/felpudo-pi
rm -rf /opt/felpudo-pi/felpudo_pi
cp -r "$ORIGEN/felpudo_pi" /opt/felpudo-pi/
chown -R "$USUARIO":"$USUARIO" /var/cache/felpudo-pi

if [[ ! -f /etc/felpudo-pi.env ]]; then
  cp "$ORIGEN/.env.example" /etc/felpudo-pi.env
  echo "    Creado /etc/felpudo-pi.env -> EDITA FELPUDO_BACKEND y FELPUDO_PI_TOKEN"
fi

echo "==> Servicio systemd"
sed "s/^User=pi/User=$USUARIO/; s/^Group=pi/Group=$USUARIO/" "$ORIGEN/felpudo-pi.service" \
  > /etc/systemd/system/felpudo-pi.service
systemctl disable --now felpudoserver.service 2>/dev/null || true   # puente TCP heredado (server.py)
systemctl daemon-reload
systemctl enable felpudo-pi.service
systemctl restart felpudo-pi.service

echo
echo "Listo. Logs en vivo:  journalctl -u felpudo-pi -f"
