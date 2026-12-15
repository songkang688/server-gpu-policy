#!/bin/bash
# 到期后从 video 组移除：不能再提交新 GPU 任务。
# 不杀进程、不加锁账号。已打开设备的任务会继续跑完。
set -euo pipefail

POLICY_DIR=/etc/htgpu-policy/users
LOG=/var/log/htgpu-policy.log
NOW=$(date +%s)

log() { echo "$(date '+%F %T') $*" >> "$LOG"; }

[ -d "$POLICY_DIR" ] || exit 0

for f in "$POLICY_DIR"/*; do
  [ -f "$f" ] || continue
  user=""
  until=""
  # shellcheck disable=SC1090
  . "$f"
  [ -n "${user:-}" ] && [ -n "${until:-}" ] || continue

  if ! id "$user" >/dev/null 2>&1; then
    continue
  fi

  until_ts=$(date -d "$until" +%s)
  in_video=0
  id -nG "$user" | grep -qw video && in_video=1

  if [ "$NOW" -ge "$until_ts" ]; then
    if [ "$in_video" -eq 1 ]; then
      gpasswd -d "$user" video >/dev/null
      running=$(ps -u "$user" -o pid,cmd --no-headers 2>/dev/null | head -20 | tr '\n' '; ')
      log "REVOKE_SUBMIT user=$user until=$until still_running='${running:-none}'"
    fi
  fi
done
