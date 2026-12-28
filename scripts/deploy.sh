#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [ -f "$ROOT_DIR/deploy.env" ]; then
  # shellcheck disable=SC1091
  set -a; source "$ROOT_DIR/deploy.env"; set +a
fi

SSH_KEY="${SSH_KEY:-}"
REMOTE="${REMOTE:-}"
SERVER_HOST="${SERVER_HOST:-}"
SERVER_PORT="${SERVER_PORT:-8086}"
WEB_OWNER="${WEB_OWNER:-www-data:www-data}"
SKIP_KINDLE=0
REBUILD_KINDLE=0

for arg in "$@"; do
  case "$arg" in
    --skip-kindle) SKIP_KINDLE=1 ;;
    --rebuild-kindle) REBUILD_KINDLE=1 ;;
  esac
done

if [ -z "$REMOTE" ]; then
  if [ -t 0 ]; then
    echo "No deploy.env found. Enter deployment settings (or copy deploy.env.example -> deploy.env):"
    read -r -p "SSH target (e.g. user@192.168.1.100): " REMOTE
    read -r -p "SSH key path (blank for default ssh-agent): " SSH_KEY
    read -r -p "LAN server IP for E-Ink clients [${REMOTE#*@}]: " SERVER_HOST
    read -r -p "LAN E-Ink HTTP port [8086]: " _port
    SERVER_PORT="${_port:-8086}"
  else
    echo "ERROR: REMOTE is not set. Copy deploy.env.example to deploy.env or set REMOTE=user@host." >&2
    exit 1
  fi
fi

if [ -z "$SERVER_HOST" ]; then
  SERVER_HOST="${REMOTE#*@}"
fi

SSH_OPTS=()
if [ -n "$SSH_KEY" ]; then
  if [ "${SSH_KEY#/}" = "$SSH_KEY" ]; then
    SSH_KEY="$ROOT_DIR/$SSH_KEY"
  fi
  SSH_OPTS=(-i "$SSH_KEY")
fi

KINDLE_SRC="$ROOT_DIR/kindle-client/src/clere_push.c"
KINDLE_BIN="$ROOT_DIR/kindle-client/bin/clere-push"

if [ "$SKIP_KINDLE" -eq 0 ]; then
  if [ "$REBUILD_KINDLE" -eq 1 ] || [ ! -x "$KINDLE_BIN" ] || [ "$KINDLE_SRC" -nt "$KINDLE_BIN" ]; then
    echo "==> Building static ARMv7 Kindle push daemon"
    if ! "$ROOT_DIR/scripts/build_kindle_client.sh"; then
      echo "WARN: Kindle ARM build failed (is Docker running?). Continuing server deploy." >&2
    fi
  fi
fi

echo "==> Syncing backend to $REMOTE:/opt/clere/backend"
ssh "${SSH_OPTS[@]}" "$REMOTE" "sudo mkdir -p /opt/clere/backend /srv/web-apps/clere /var/www/clere /etc/clere /var/lib/clere"

tar -C "$ROOT_DIR/backend" --exclude='.venv' --exclude='__pycache__' --exclude='.pytest_cache' -czf - . \
  | ssh "${SSH_OPTS[@]}" "$REMOTE" "sudo tar -xzf - -C /opt/clere/backend"

echo "==> Syncing frontend to $REMOTE:/srv/web-apps/clere"
tar -C "$ROOT_DIR/frontend" -czf - . \
  | ssh "${SSH_OPTS[@]}" "$REMOTE" "sudo tar -xzf - -C /srv/web-apps/clere && sudo chown -R $WEB_OWNER /srv/web-apps/clere && sudo chmod -R g+rwX /srv/web-apps/clere"

if [ -f "$ROOT_DIR/android-client/dist/clere-kiosk.apk" ]; then
  echo "==> Syncing Clere Android Kiosk APK to $REMOTE:/var/lib/clere/photos/apk"
  ssh "${SSH_OPTS[@]}" "$REMOTE" "sudo mkdir -p /var/lib/clere/photos/apk"
  tar -C "$ROOT_DIR/android-client/dist" -czf - clere-kiosk.apk clere-kiosk.apk.meta.json 2>/dev/null \
    | ssh "${SSH_OPTS[@]}" "$REMOTE" "sudo tar -xzf - -C /var/lib/clere/photos/apk && sudo chown -R clere:clere /var/lib/clere/photos/apk"
fi

echo "==> Syncing Caddyfile (if Caddy is installed)"
sed -e "s|{{SERVER_HOST}}|$SERVER_HOST|g" -e "s|{{SERVER_PORT}}|$SERVER_PORT|g" "$ROOT_DIR/caddy/clere.caddyfile" \
  | ssh "${SSH_OPTS[@]}" "$REMOTE" "cat > /tmp/clere.caddyfile"
ssh "${SSH_OPTS[@]}" "$REMOTE" "
  if [ -d /etc/caddy/sites-enabled ] && [ -f /etc/caddy/sites-enabled/clere.caddyfile ]; then
    sudo mv /tmp/clere.caddyfile /etc/caddy/sites-enabled/clere.caddyfile
    sudo systemctl reload caddy || true
  elif [ -d /etc/caddy/conf.d ] && [ -f /etc/caddy/conf.d/clere.caddyfile ]; then
    sudo mv /tmp/clere.caddyfile /etc/caddy/conf.d/clere.caddyfile
    sudo systemctl reload caddy || true
  else
    rm -f /tmp/clere.caddyfile
  fi
"

echo "==> Installing systemd unit and fixing permissions"
scp "${SSH_OPTS[@]}" "$ROOT_DIR/systemd/clere.service" "$REMOTE:/tmp/clere.service"
ssh "${SSH_OPTS[@]}" "$REMOTE" "
  sudo mv /tmp/clere.service /etc/systemd/system/clere.service
  sudo chown -R clere:clere /opt/clere /etc/clere /var/lib/clere
  sudo chown -R clere:www-data /var/www/clere
  sudo chmod 755 /var/www/clere
  sudo /opt/clere/.venv/bin/pip install --quiet -r /opt/clere/backend/requirements.txt
  sudo systemctl daemon-reload
  sudo systemctl enable --now clere.service
  sudo systemctl restart clere.service
"

echo "==> Checking service health"
sleep 2
ssh "${SSH_OPTS[@]}" "$REMOTE" "curl -fsS http://127.0.0.1:8087/api/health && echo ''"

if [ "$SKIP_KINDLE" -eq 0 ]; then
  echo "==> Deploying kindle-client to Kindle PW1 via $REMOTE"
  tar -C "$ROOT_DIR/kindle-client" --exclude='src' --exclude='config.env' -czf - . \
    | ssh "${SSH_OPTS[@]}" "$REMOTE" "cat > /tmp/kindle-client.tar.gz"
  ssh "${SSH_OPTS[@]}" "$REMOTE" "
    KINDLE_IP=\"\${KINDLE_IP:-${KINDLE_IP:-}}\"
    if [ -z \"\$KINDLE_IP\" ] && [ -f /etc/clere/config.json ]; then
      KINDLE_IP=\$(python3 -c 'import json; d=json.load(open(\"/etc/clere/config.json\")); print((d.get(\"display\") or {}).get(\"kindle_ip\", \"\"))' 2>/dev/null || true)
    fi
    if [ -z \"\$KINDLE_IP\" ]; then
      echo 'WARN: No Kindle IP configured; skipping Kindle deploy.'
      rm -f /tmp/kindle-client.tar.gz
      exit 0
    fi
    KSSH='sudo -u clere ssh -i /var/lib/clere/.ssh/id_ed25519 -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null'
    if \$KSSH \"root@\$KINDLE_IP\" 'mkdir -p /mnt/us/dashboard/bin' 2>/dev/null; then
      \$KSSH \"root@\$KINDLE_IP\" 'tar -xzf - -C /mnt/us/dashboard && chmod +x /mnt/us/dashboard/*.sh /mnt/us/dashboard/touch_daemon.lua 2>/dev/null || true; [ -f /mnt/us/dashboard/bin/clere-push ] && chmod +x /mnt/us/dashboard/bin/clere-push || true' < /tmp/kindle-client.tar.gz
      \$KSSH \"root@\$KINDLE_IP\" 'printf \"SERVER_HOST=%s\nSERVER_PORT=%s\n\" \"$SERVER_HOST\" \"$SERVER_PORT\" > /mnt/us/dashboard/config.env'
      \$KSSH \"root@\$KINDLE_IP\" 'if [ -f /tmp/clere_dashboard.pid ] && kill -0 \$(cat /tmp/clere_dashboard.pid 2>/dev/null) 2>/dev/null; then sh /mnt/us/dashboard/start_dashboard.sh; fi'
      echo \"==> Kindle (\$KINDLE_IP) updated!\"
    else
      echo \"WARN: Kindle (\$KINDLE_IP) unreachable over SSH; skipping Kindle deploy.\"
    fi
    rm -f /tmp/kindle-client.tar.gz
  "
fi

echo "==> Deploy complete!"
