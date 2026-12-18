#!/usr/bin/env bash
set -euo pipefail
cd /opt/zflow
if [[ "$(id -un)" != zflow ]]; then echo "请使用 sudo -u zflow 执行"; exit 1; fi
set -a
source /etc/zflow/collector.env
set +a
exec .venv/bin/python -m backend "$@"
