# 按 /etc/htgpu-policy/users/<用户> 限制可见 GPU。
# 到期后变量仍在，但用户已不在 video 组，新计算发不上去；ht-smi 仍可看。
if [ -z "${USER:-}" ]; then
  return 0 2>/dev/null || exit 0
fi
_pol="/etc/htgpu-policy/users/${USER}"
if [ -f "$_pol" ]; then
  _gpus=""
  _until=""
  # shellcheck disable=SC1090
  . "$_pol"
  if [ -n "${gpus:-}" ]; then
    export HC_VISIBLE_DEVICES="$gpus"
    export HPCC_VISIBLE_DEVICES="$gpus"
  fi
  unset _gpus _until gpus until user 2>/dev/null || true
fi
unset _pol

alias nvidia-smi='ht-smi'
