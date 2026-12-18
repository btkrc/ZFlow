#!/usr/bin/env bash
set -euo pipefail
if [[ "$(id -un)" != zflow ]]; then echo "请使用 sudo -u zflow 执行"; exit 1; fi
umask 077
source /etc/zflow/collector.env
python3 - "$ZFLOW_DB" "${1:?请指定新的备份文件路径}" <<'PY'
import sqlite3
import sys
from pathlib import Path
src, dst = map(Path,sys.argv[1:])
with sqlite3.connect(src.resolve().as_uri()+"?mode=ro",uri=True) as live:
    dst.touch(mode=0o600,exist_ok=False)
    with sqlite3.connect(dst) as out:
        live.backup(out,pages=256)
        if out.execute("pragma integrity_check").fetchone()!=("ok",):
            raise RuntimeError("备份校验失败")
print(dst)
PY
