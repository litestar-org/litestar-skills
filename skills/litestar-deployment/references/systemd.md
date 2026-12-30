# systemd Native Deployment

- [Web Service Unit](#web-service-unit)
- [Background Worker Unit](#background-worker-unit)
- [Setup Commands](#setup-commands)
- [Key Decisions and Reverse Proxy](#key-decisions-and-reverse-proxy)

Run Litestar directly on Linux hosts with hardened systemd units for web and worker processes behind nginx or Caddy.

## Web Service Unit

```ini
# /etc/systemd/system/litestar.service
[Unit]
Description=Litestar ASGI Application
After=network.target postgresql.service redis.service
Wants=postgresql.service redis.service

[Service]
Type=exec
User=litestar
Group=litestar
WorkingDirectory=/opt/litestar/app
Environment=LITESTAR_APP=app.server.asgi:create_app
Environment=LITESTAR_HOST=0.0.0.0
Environment=LITESTAR_PORT=8000
EnvironmentFile=/opt/litestar/.env
ExecStart=/opt/litestar/app/.venv/bin/litestar run --host 0.0.0.0 --port 8000
KillSignal=SIGINT
TimeoutStopSec=30
Restart=on-failure
RestartSec=5
StartLimitBurst=5
StartLimitIntervalSec=60
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/opt/litestar/app/logs
PrivateTmp=true
CapabilityBoundingSet=CAP_NET_BIND_SERVICE

[Install]
WantedBy=multi-user.target
```

## Background Worker Unit

```ini
# /etc/systemd/system/litestar-worker.service
[Unit]
Description=Litestar Background Worker
After=network.target postgresql.service redis.service
Wants=postgresql.service redis.service

[Service]
Type=exec
User=litestar
Group=litestar
WorkingDirectory=/opt/litestar/app
EnvironmentFile=/opt/litestar/.env
# litestar-saq:
ExecStart=/opt/litestar/app/.venv/bin/litestar workers run
# litestar-queues:
# ExecStart=/opt/litestar/app/.venv/bin/litestar queues run --max-concurrency 10 --drain-timeout 30.0
KillSignal=SIGINT
TimeoutStopSec=120
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
```

## Setup Commands

```bash
sudo useradd --system --shell /usr/sbin/nologin --home-dir /opt/litestar litestar
sudo mkdir -p /opt/litestar/app
cd /opt/litestar/app && uv venv && uv pip install /path/to/app-1.0.0-py3-none-any.whl
sudo touch /opt/litestar/.env && sudo chmod 600 /opt/litestar/.env && sudo chown litestar:litestar /opt/litestar/.env
sudo systemctl daemon-reload
sudo systemctl enable --now litestar.service litestar-worker.service
sudo journalctl -u litestar.service -f
```

## Key Decisions and Reverse Proxy

- `KillSignal=SIGINT` matches Granian graceful shutdown (`TimeoutStopSec=30` web, `120` worker).
- `ProtectSystem=strict` keeps the filesystem read-only except `ReadWritePaths`; `EnvironmentFile` stays `0600`.
- Terminate TLS in nginx or Caddy and forward `Host`, `X-Real-IP`, `X-Forwarded-For`, and `X-Forwarded-Proto`:

```nginx
upstream litestar { server 127.0.0.1:8000; }

server {
    listen 443 ssl http2;
    server_name app.example.com;
    ssl_certificate /etc/letsencrypt/live/app.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/app.example.com/privkey.pem;
    location / {
        proxy_pass http://litestar;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```
