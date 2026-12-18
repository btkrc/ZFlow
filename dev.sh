#!/usr/bin/env bash
# 在项目根目录共用同一个行情库，任一服务退出时收回其余服务。
set -euo pipefail
export PYTHONUTF8=1
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

python=.venv/bin/python
if [[ -x .venv/Scripts/python.exe ]]; then
    python=.venv/Scripts/python.exe
elif [[ ! -x $python ]]; then
    python=$(command -v python3 || command -v python || true)
fi
if [[ -z $python ]] || ! "$python" -c 'import uvicorn, fastapi, websockets'; then
    echo '请先按 README.md 创建 Python 虚拟环境并安装 requirements.txt。' >&2
    exit 1
fi
if ! command -v node >/dev/null || [[ ! -f frontend/node_modules/next/dist/bin/next ]]; then
    echo '请先安装 Node.js 并在 frontend 目录执行 npm ci。' >&2
    exit 1
fi

export ZFLOW_DB="${ZFLOW_DB:-data/local.sqlite}"
export ZFLOW_API_ORIGIN=http://127.0.0.1:8000
# 提前检查固定端口，避免重复启动时先写入行情库。
"$python" - <<'PY'
import socket
for port in (8000, 3000):
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", port))
        except OSError as exc:
            raise SystemExit(f"本机端口 {port} 不可用，启动取消。{exc}")
PY

pids=()
cleanup() {
    trap - EXIT
    trap '' INT TERM HUP
    echo '正在停止本次启动的服务…'
    for pid in "${pids[@]}"; do
        kill -0 "$pid" 2>/dev/null || continue
        if [[ -r /proc/$pid/winpid ]]; then
            # Git Bash 下同时停止 Windows 虚拟环境和 Next.js 派生进程。
            winpid=$(<"/proc/$pid/winpid") || continue
            if command -v pwsh.exe >/dev/null; then
                ZFLOW_CHILD="$winpid" pwsh.exe -NoProfile -NonInteractive -Command '
                    $child = Get-Process -Id $env:ZFLOW_CHILD -ErrorAction SilentlyContinue
                    if ($child) { $child.Kill($true) }
                ' && continue
            fi
            MSYS2_ARG_CONV_EXCL='*' taskkill.exe /PID "$winpid" /T /F >/dev/null || kill -TERM "$pid" || true
        else
            kill -TERM "$pid" 2>/dev/null || true
        fi
    done
    wait || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP

echo "行情库 $ZFLOW_DB，仅持续采集已启用的监控资产。按 Ctrl+C 停止全部服务。"
echo "前端 http://127.0.0.1:3000  接口 $ZFLOW_API_ORIGIN/docs"
"$python" -m backend run &
pids+=("$!")
"$python" -m uvicorn backend.api:app --host 127.0.0.1 --port 8000 --workers 1 &
pids+=("$!")
(cd frontend && exec node node_modules/next/dist/bin/next dev --hostname 127.0.0.1 --port 3000) &
pids+=("$!")

status=0
wait -n || status=$?
echo "有服务已退出，退出码 $status。" >&2
exit "$status"
