# Docker Compose

- [Application Stack](#application-stack)
- [Infrastructure-Only Stack](#infrastructure-only-stack)
- [Usage and Design Decisions](#usage-and-design-decisions)
- [Example Environment File](#example-environment-file)

Local and staging Compose stacks for the Litestar app, background worker, migrator, PostgreSQL, and Valkey.

## Application Stack

```yaml
services:
  cache:
    image: valkey/valkey:latest
    ports: ["16379:6379"]
    hostname: cache
    command: valkey-server --appendonly yes
    volumes: [cache-data:/data]
    restart: unless-stopped
    healthcheck:
      test: ["CMD", "valkey-cli", "ping"]
      interval: 1s
      timeout: 3s
      retries: 30

  db:
    image: postgres:latest
    ports: ["15432:5432"]
    hostname: db
    environment:
      POSTGRES_PASSWORD: "app"
      POSTGRES_USER: "app"
      POSTGRES_DB: "app"
    volumes: [db-data:/var/lib/postgresql]
    restart: unless-stopped
    healthcheck:
      test: ["CMD", "pg_isready", "-U", "app"]
      interval: 2s
      timeout: 3s
      retries: 40

  app:
    build:
      context: .
      dockerfile: tools/deploy/docker/Dockerfile.distroless
    restart: always
    depends_on:
      db: { condition: service_healthy }
      cache: { condition: service_healthy }
    ports: ["8000:8000"]
    environment:
      VITE_DEV_MODE: "false"
      SAQ_USE_SERVER_LIFESPAN: "false"
    env_file: [.env.docker]

  worker:
    build:
      context: .
      dockerfile: tools/deploy/docker/Dockerfile.distroless
    # litestar-saq: litestar workers run | litestar-queues: litestar queues run
    command: litestar workers run
    restart: always
    depends_on:
      db: { condition: service_healthy }
      cache: { condition: service_healthy }
    env_file: [.env.docker]

  migrator:
    build:
      context: .
      dockerfile: tools/deploy/docker/Dockerfile.distroless
    restart: "no"
    # advanced-alchemy: litestar database upgrade --no-prompt
    # sqlspec:          litestar db upgrade --no-prompt
    command: litestar database upgrade --no-prompt
    env_file: [.env.docker]
    depends_on:
      db: { condition: service_healthy }
      cache: { condition: service_healthy }

volumes:
  db-data: {}
  cache-data: {}
```

## Infrastructure-Only Stack

Run backing services in Docker while developing the app locally:

```yaml
services:
  cache:
    image: valkey/valkey:latest
    ports: ["16379:6379"]
    command: valkey-server --appendonly yes
    volumes: [cache-data:/data]
    healthcheck:
      test: ["CMD", "valkey-cli", "ping"]
      interval: 1s
      timeout: 3s
      retries: 30

  db:
    image: postgres:latest
    ports: ["15432:5432"]
    environment:
      POSTGRES_PASSWORD: "app"
      POSTGRES_USER: "app"
      POSTGRES_DB: "app"
    volumes: [db-data:/var/lib/postgresql]
    healthcheck:
      test: ["CMD", "pg_isready", "-U", "app"]
      interval: 2s
      timeout: 3s
      retries: 40

  mailpit:
    image: axllent/mailpit:latest
    ports: ["18025:8025", "11025:1025"]
    healthcheck:
      test: ["CMD", "sh", "-c", "wget --no-verbose --tries=1 --spider http://localhost:8025/livez || exit 1"]
      interval: 10s
      timeout: 5s
      retries: 3

  storage:
    image: rustfs/rustfs:latest
    ports: ["19000:9000", "19001:9001"]
    environment:
      RUSTFS_ACCESS_KEY: "app"
      RUSTFS_SECRET_KEY: "app"
      RUSTFS_VOLUMES: "/data"
      RUSTFS_CONSOLE_ENABLE: "true"
    volumes: [storage-data:/data]

volumes:
  db-data: {}
  cache-data: {}
  storage-data: {}
```

## Usage and Design Decisions

```bash
docker compose -f docker-compose.infra.yml up -d
docker compose up -d
docker compose run --rm migrator
```

| Decision | Rationale |
| --- | --- |
| Valkey over Redis | Drop-in BSD-licensed Redis replacement |
| Port offsets (`15432`, `16379`) | Avoid collisions with host Postgres/Redis |
| `condition: service_healthy` | App and worker wait for ready dependencies |
| Dedicated `migrator` (`restart: "no"`) | Applies migrations once and exits |
| `SAQ_USE_SERVER_LIFESPAN: "false"` | App and worker manage SAQ lifecycle separately |

## Example Environment File

```bash
LITESTAR_APP=app.server.asgi:create_app
SECRET_KEY=change-me-in-production
DATABASE_URL=postgresql+asyncpg://app:app@db:5432/app
SAQ_REDIS_URL=redis://cache:6379/0
LITESTAR_HOST=0.0.0.0
LITESTAR_PORT=8000
LOG_LEVEL=DEBUG
```

Keep `.env.docker` untracked in git.
