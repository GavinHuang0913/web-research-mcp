#!/usr/bin/env bash
set -euo pipefail
APP=/opt/web-research-mcp
USER_NAME=${SERVICE_USER:-sysadmin}
sudo mkdir -p "$APP"
sudo rsync -a --delete --exclude .venv --exclude 'data/*.db*' ./ "$APP"/
sudo mkdir -p "$APP/data"
sudo chown -R "$USER_NAME:$USER_NAME" "$APP"
cd "$APP"
sudo -u "$USER_NAME" uv venv --python 3.12 .venv
sudo -u "$USER_NAME" uv pip install --python .venv/bin/python -e .
sudo -u "$USER_NAME" .venv/bin/playwright install chromium
if [[ ! -f /etc/web-research-mcp.env ]]; then
  sudo tee /etc/web-research-mcp.env >/dev/null <<EOF
WEB_RESEARCH_CONFIG=$APP/config/config.yaml
WEB_RESEARCH_API_TOKEN=$(openssl rand -hex 32)
EOF
  sudo chmod 600 /etc/web-research-mcp.env
fi
sudo cp deploy/web-research-mcp.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now web-research-mcp
