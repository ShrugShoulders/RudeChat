#!/usr/bin/env bash
# Sets up a Let's Encrypt cert for ZNC with acme.sh and adds an SSL listener.
#
# Usage (run on the ZNC server, as the user that runs ZNC, not root):
#   ./setup-znc-ssl.sh <domain> <email> [znc_port] [extra_domain ...]
# Example:
#   ./setup-znc-ssl.sh shrugz.net you@example.com 1337 www.shrugz.net
#
# Needs sudo for installing socat and opening firewall ports.
# Port 80 must be reachable from the internet while the cert is issued and renewed.

set -euo pipefail

DOMAIN="${1:-}"
EMAIL="${2:-}"
ZNC_PORT="${3:-1337}"
shift 3 2>/dev/null || shift $# 2>/dev/null || true
EXTRA_DOMAINS=("$@")

ZNC_DATA="${ZNC_DATA:-$HOME/.znc}"
ZNC_CONF="$ZNC_DATA/configs/znc.conf"

# A leftover LE_WORKING_DIR from another install (often /root/.acme.sh) breaks
# the installer for non-root users. Force everything into this user's home.
unset LE_CONFIG_HOME LE_WORKING_DIR ACME_HOME
export LE_WORKING_DIR="$HOME/.acme.sh"
ACME="$LE_WORKING_DIR/acme.sh"

log()  { printf '\n==> %s\n' "$*"; }
warn() { printf 'WARNING: %s\n' "$*" >&2; }
die()  { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

[ -n "$DOMAIN" ] && [ -n "$EMAIL" ] || die "Usage: $0 <domain> <email> [znc_port] [extra_domain ...]"
[ "$(id -u)" -ne 0 ] || die "Run as the user that runs ZNC, not root."
[[ "$ZNC_PORT" =~ ^[0-9]+$ ]] && [ "$ZNC_PORT" -ge 1024 ] && [ "$ZNC_PORT" -le 65535 ] || die "Invalid ZNC port: $ZNC_PORT"
command -v znc >/dev/null || die "znc is not installed or not on PATH."
[ -f "$ZNC_CONF" ] || die "No ZNC config at $ZNC_CONF. Run 'znc --makeconf' first, or set ZNC_DATA."
command -v sudo >/dev/null || die "sudo is required."

# --- 1. Dependencies (acme.sh standalone mode needs socat) -------------------
log "Checking dependencies"
if ! command -v socat >/dev/null; then
  if   command -v apt-get >/dev/null; then sudo apt-get update -y && sudo apt-get install -y socat curl
  elif command -v dnf     >/dev/null; then sudo dnf install -y socat curl
  elif command -v yum     >/dev/null; then sudo yum install -y socat curl
  else die "Install socat manually, then re-run."
  fi
fi

# Non-root users can't bind port 80. Give socat (and only socat) that one capability.
if ! command -v setcap >/dev/null; then
  if   command -v apt-get >/dev/null; then sudo apt-get install -y libcap2-bin
  elif command -v dnf     >/dev/null; then sudo dnf install -y libcap
  elif command -v yum     >/dev/null; then sudo yum install -y libcap
  else die "Install setcap (libcap) manually, then re-run."
  fi
fi
SOCAT_BIN="$(readlink -f "$(command -v socat)")"
if ! getcap "$SOCAT_BIN" 2>/dev/null | grep -q cap_net_bind_service; then
  log "Allowing socat to bind port 80"
  sudo setcap 'cap_net_bind_service=+ep' "$SOCAT_BIN"
fi

# Something else already listening on 80 (nginx, apache) would also block validation.
if ss -ltn 2>/dev/null | awk '{print $4}' | grep -Eq '(:|\])80$'; then
  die "Port 80 is already in use. Stop that service during issuance, or use DNS validation."
fi

# --- 2. Firewall --------------------------------------------------------------
log "Opening ports 80 and $ZNC_PORT"
if command -v ufw >/dev/null && sudo ufw status | grep -q "Status: active"; then
  sudo ufw allow 80/tcp
  sudo ufw allow "$ZNC_PORT"/tcp
elif command -v firewall-cmd >/dev/null && sudo firewall-cmd --state >/dev/null 2>&1; then
  sudo firewall-cmd --permanent --add-port=80/tcp
  sudo firewall-cmd --permanent --add-port="$ZNC_PORT"/tcp
  sudo firewall-cmd --reload
else
  warn "No active ufw or firewalld found. Open 80/tcp and $ZNC_PORT/tcp yourself if needed."
fi
warn "If this is a cloud server, also check the provider's cloud firewall."

# --- 3. Install acme.sh -------------------------------------------------------
if [ ! -x "$ACME" ]; then
  log "Installing acme.sh"
  curl -fsSL https://get.acme.sh | sh -s email="$EMAIL"
fi
[ -x "$ACME" ] || die "acme.sh did not install to $ACME"

# --- 4. Helper that builds znc.pem and reloads ZNC (used on every renewal) ----
log "Writing renewal hook"
mkdir -p "$ZNC_DATA"
HOOK="$ZNC_DATA/reload-cert.sh"
cat > "$HOOK" <<EOF
#!/bin/sh
set -e
cat "$ZNC_DATA/$DOMAIN.key" "$ZNC_DATA/$DOMAIN.fullchain" > "$ZNC_DATA/znc.pem.new"
chmod 600 "$ZNC_DATA/znc.pem.new"
mv "$ZNC_DATA/znc.pem.new" "$ZNC_DATA/znc.pem"
if systemctl is-active --quiet znc 2>/dev/null; then
  sudo systemctl restart znc || true
else
  pkill -SIGHUP -x znc || true
fi
EOF
chmod 700 "$HOOK"

# --- 5. Issue and install the cert -------------------------------------------
log "Issuing certificate for $DOMAIN ${EXTRA_DOMAINS[*]:-}"
DOMAIN_ARGS=(-d "$DOMAIN")
for d in "${EXTRA_DOMAINS[@]:-}"; do [ -n "$d" ] && DOMAIN_ARGS+=(-d "$d"); done

"$ACME" --set-default-ca --server letsencrypt
# Exit code 2 means "already issued and not due for renewal", which is fine.
"$ACME" --issue --standalone "${DOMAIN_ARGS[@]}" || [ $? -eq 2 ]

log "Installing certificate into $ZNC_DATA"
"$ACME" --install-cert -d "$DOMAIN" \
  --key-file       "$ZNC_DATA/$DOMAIN.key" \
  --fullchain-file "$ZNC_DATA/$DOMAIN.fullchain" \
  --reloadcmd      "$HOOK"
chmod 600 "$ZNC_DATA/$DOMAIN.key"
[ -s "$ZNC_DATA/znc.pem" ] || die "znc.pem was not created."

# --- 6. Add the SSL listener to znc.conf --------------------------------------
if grep -Eq "^[[:space:]]*Port[[:space:]]*=[[:space:]]*\+?$ZNC_PORT[[:space:]]*$" "$ZNC_CONF"; then
  log "znc.conf already has a listener on $ZNC_PORT, leaving it alone"
else
  log "Adding SSL listener on $ZNC_PORT (ZNC will restart briefly)"
  cp "$ZNC_CONF" "$ZNC_CONF.bak.$(date +%Y%m%d%H%M%S)"

  USE_SYSTEMD=0
  if systemctl is-active --quiet znc 2>/dev/null; then
    USE_SYSTEMD=1
    sudo systemctl stop znc
  elif pgrep -x znc >/dev/null; then
    pkill -SIGTERM -x znc
  fi
  for _ in $(seq 1 20); do pgrep -x znc >/dev/null || break; sleep 0.5; done
  pgrep -x znc >/dev/null && die "ZNC did not stop. Stop it manually and re-run."

  awk -v port="$ZNC_PORT" '
    !done && /^[[:space:]]*<Listener/ {
      print "<Listener listener" port ">"
      print "\tPort = " port
      print "\tIPv4 = true"
      print "\tIPv6 = false"
      print "\tSSL = true"
      print "</Listener>"
      done = 1
    }
    { print }
    END { if (!done) {
      print "<Listener listener" port ">"
      print "\tPort = " port
      print "\tIPv4 = true"
      print "\tIPv6 = false"
      print "\tSSL = true"
      print "</Listener>"
    } }
  ' "$ZNC_CONF" > "$ZNC_CONF.tmp"
  mv "$ZNC_CONF.tmp" "$ZNC_CONF"

  if [ "$USE_SYSTEMD" -eq 1 ]; then sudo systemctl start znc; else znc; fi
  sleep 2
fi

# --- 7. Verify -----------------------------------------------------------------
log "Verifying TLS on $DOMAIN:$ZNC_PORT"
if echo | openssl s_client -connect "$DOMAIN:$ZNC_PORT" -servername "$DOMAIN" 2>/dev/null \
     | openssl x509 -noout -subject -issuer -dates; then
  log "Done. Connect your IRC client to $DOMAIN port $ZNC_PORT with SSL on."
else
  warn "Could not read a cert from $DOMAIN:$ZNC_PORT. Check that ZNC is running, DNS resolves, and the port is open."
  exit 1
fi

cat <<EOF

Notes:
- Renewals run from cron (installed by acme.sh) and rebuild $ZNC_DATA/znc.pem through $HOOK.
- Test renewal once with: $ACME --renew -d $DOMAIN --force
- If a renewed cert doesn't show up, ZNC may not reload on SIGHUP in your version. Restart it.
- Your config backup is next to znc.conf (znc.conf.bak.*).
EOF
