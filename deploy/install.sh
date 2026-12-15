#!/bin/bash
# 在一台新的 Linux 机器上复刻显卡账号平台。不会导入旧账号和密码。
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CONF=/etc/htgpu-platform.conf

if [[ "$(id -u)" -ne 0 ]]; then
  echo "请用 root 运行: sudo bash deploy/install.sh"
  exit 1
fi

if [[ ! -f "$CONF" ]]; then
  install -m 644 "$ROOT/deploy/htgpu-platform.conf.example" "$CONF"
  echo "已生成 $CONF"
  echo "先改管理员、家目录和显卡程序路径，再重新运行本脚本。"
  exit 0
fi

set -a
# shellcheck disable=SC1090
source "$CONF"
set +a

: "${HOME_ROOT:?HOME_ROOT 未设置}"
: "${CONSOLE_USER:?CONSOLE_USER 未设置}"
INSTALL_DIR="${INSTALL_DIR:-/opt/gpu-console}"
SMI_BIN="${SMI_BIN:-/usr/bin/ht-smi}"
SMI_REAL="${SMI_REAL:-/opt/htdriver/bin/ht-smi.real}"
HTTP_PORTS="${HTTP_PORTS:-8787,8080}"
PROXY_PORT="${PROXY_PORT:-80}"
PYTHON="${PYTHON:-/usr/bin/python3}"

if ! id "$CONSOLE_USER" >/dev/null 2>&1; then
  echo "网页运行账号 $CONSOLE_USER 不存在。请先创建，或修改 $CONF。"
  exit 1
fi
CONSOLE_GROUP="${CONSOLE_GROUP:-$(id -gn "$CONSOLE_USER")}"

if ! "$PYTHON" -c 'import flask' >/dev/null 2>&1; then
  if command -v apt-get >/dev/null 2>&1; then
    apt-get update
    apt-get install -y python3-flask
  fi
fi
if ! "$PYTHON" -c 'import flask' >/dev/null 2>&1; then
  "$PYTHON" -m pip install -r "$ROOT/console/requirements.txt"
fi

install -d -m 755 "$INSTALL_DIR/static" "$HOME_ROOT" /etc/htgpu-policy/users /var/lib/htgpu-usage
install -d -m 700 /etc/htgpu-policy/secrets
install -m 755 "$ROOT/console/app.py" "$INSTALL_DIR/app.py"
install -m 755 "$ROOT/console/proxy80.py" "$INSTALL_DIR/proxy80.py"
install -m 644 "$ROOT/console/static/index.html" "$INSTALL_DIR/static/index.html"
install -m 644 "$ROOT/console/requirements.txt" "$INSTALL_DIR/requirements.txt"

install -m 755 "$ROOT/sbin/gpu-console-ctl" /usr/local/sbin/gpu-console-ctl
install -m 755 "$ROOT/sbin/htgpu-policy-enforce.sh" /usr/local/sbin/htgpu-policy-enforce.sh
install -m 755 "$ROOT/sbin/nvidia-smi" /usr/local/bin/nvidia-smi

if [[ -x "$SMI_REAL" ]]; then
  install -m 755 "$ROOT/sbin/ht-smi-wrap" "$SMI_BIN"
  install -m 755 "$ROOT/sbin/ht-smi-wrap" /usr/bin/ht-smi
elif [[ -x "$SMI_BIN" ]] && ! grep -q filter_processes "$SMI_BIN"; then
  install -d -m 755 "$(dirname "$SMI_REAL")"
  mv "$SMI_BIN" "$SMI_REAL"
  install -m 755 "$ROOT/sbin/ht-smi-wrap" "$SMI_BIN"
  install -m 755 "$ROOT/sbin/ht-smi-wrap" /usr/bin/ht-smi
  echo "原显卡程序已改名为 $SMI_REAL"
else
  echo "未找到 $SMI_REAL，账号平台会装上，显卡命令过滤先不启用。"
fi

install -m 644 "$ROOT/profile.d/htgpu-policy.sh" /etc/profile.d/htgpu-policy.sh
install -m 644 "$ROOT/cron/htgpu-policy" /etc/cron.d/htgpu-policy
install -m 644 "$ROOT/cron/gpu-console-usage" /etc/cron.d/gpu-console-usage

cat > /etc/sudoers.d/gpu-console << EOF
# 网页只能通过这一条命令做账号和显卡变更。
$CONSOLE_USER ALL=(root) NOPASSWD: /usr/local/sbin/gpu-console-ctl
EOF
chmod 440 /etc/sudoers.d/gpu-console
if command -v visudo >/dev/null 2>&1; then
  visudo -cf /etc/sudoers.d/gpu-console
fi

if [[ ! -s /etc/htgpu-policy/admins && -n "${SEED_ADMINS:-}" ]]; then
  echo "$SEED_ADMINS" | tr ',' '\n' | sed '/^$/d' > /etc/htgpu-policy/admins
  chmod 644 /etc/htgpu-policy/admins
fi

FIRST_PORT="${HTTP_PORTS%%,*}"
cat > /etc/systemd/system/gpu-console.service << EOF
[Unit]
Description=GPU account console
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$CONSOLE_USER
Group=$CONSOLE_GROUP
WorkingDirectory=$INSTALL_DIR
Environment=GPU_CONSOLE_PORTS=$HTTP_PORTS
Environment=H3_UPSTREAM=${H3_UPSTREAM:-}
ExecStart=$PYTHON $INSTALL_DIR/app.py
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/systemd/system/gpu-console-80.service << EOF
[Unit]
Description=GPU console port proxy
After=gpu-console.service
Requires=gpu-console.service

[Service]
Type=simple
User=root
Environment=GPU_CONSOLE_UPSTREAM=$FIRST_PORT
Environment=GPU_CONSOLE_PROXY_PORTS=$PROXY_PORT
ExecStart=$PYTHON $INSTALL_DIR/proxy80.py
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now gpu-console.service
if [[ "$PROXY_PORT" != "0" ]]; then
  systemctl enable --now gpu-console-80.service
fi

echo "安装完成。"
echo "管理页: http://$(hostname -I | awk '{print $1}'):${PROXY_PORT}/"
echo "新机器上还没有业务账号。用管理员登录后，在网页里建账号、分卡、设到期时间。"
