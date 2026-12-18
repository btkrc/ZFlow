#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ $EUID != 0 ]]; then echo "请使用 sudo 执行安装"; exit 1; fi
python3 -c 'import sys; assert sys.version_info >= (3,10)'
if ! id zflow >/dev/null 2>&1; then
    useradd --system --user-group --home-dir /var/lib/zflow --shell /usr/sbin/nologin zflow
fi
install -d -m 755 /opt/zflow /opt/zflow/backend /etc/zflow
install -d -m 700 -o zflow -g zflow /var/lib/zflow
if [[ ! -e /etc/zflow/collector.env ]]; then
    sed 's|^ZFLOW_DB=.*|ZFLOW_DB=/var/lib/zflow/market.sqlite|' .env.example > /etc/zflow/collector.env
    chown root:zflow /etc/zflow/collector.env
    chmod 640 /etc/zflow/collector.env
fi
python3 -m venv /opt/zflow/.venv
/opt/zflow/.venv/bin/python -m pip install -r requirements.txt
install -m 644 backend/*.py /opt/zflow/backend/
install -m 644 deploy/zflow.service /etc/systemd/system/zflow.service
install -m 755 deploy/manage.sh /opt/zflow/manage.sh
systemctl daemon-reload
echo "已安装，请核对 /etc/zflow/collector.env 并手动启动服务"
