---
name: pg-up
description: Stand up (or make sure it is running) a local Postgres dev database in a Docker or Podman container for the current project - idempotent create/start, per-project parameters derived from the project's own config. Use when the project needs a local database, before running integration tests or the app against Postgres, or when the user asks to start a local DB ("postaw bazę", "odpal postgresa do projektu", "start local db"). Also available as /dev-env:pg-up.
---

Runs `pg-up.sh`, which sits next to this file, to create-or-start a per-project Postgres
container. The script is idempotent: creating a missing container, starting a stopped one, and
no-op'ing on an already-running one are all "just run it" - never ask the user whether it's safe
to run.

## Before running: work out the parameters

Don't reuse the same container name/db/user across projects, and don't ask the user to fill in a
form every time. Derive parameters from the project itself, in this order:

1. **Look for existing config first** - this is the common case for a project that already has
   code expecting a specific connection. Check, in the current project:
   - Spring: `application.properties` / `application.yml` (`spring.datasource.*`), or
     `ConfigMap`/`Secret` YAML under `infra/`/`k8s/`
   - Quarkus: `application.properties` (`quarkus.datasource.*`, `%dev.` profile first)
   - `docker-compose.yml` (a `postgres`/`db` service's `environment:`)
   - `.env` / `.env.local` (`DATABASE_URL`, `DB_*`, `POSTGRES_*`)

   If found, use those exact values (db name, user, password, port) so the container matches what
   the app already expects. Don't invent different ones.

2. **Nothing found (fresh project)** - derive sensible defaults from the project directory name,
   e.g. for a project dir `price-producer-api`:
   - container name: `<project>-db` (e.g. `price-producer-api-db`)
   - db name / user: snake_case of the project, e.g. `price_producer_api`
   - password: a short random string
   - port: 5432 (the script auto-bumps to the next free port if taken - this is how multiple
     projects' DBs coexist without collisions, so don't hardcode around it)

   If the project has no datasource config yet, mention after standing up the container that you
   can wire the connection details into the project's config - do it only if asked, or if it's an
   obvious part of the task at hand (e.g. mid-scaffolding a new service).

3. **Multi-service monorepo** - each service that needs its own database gets its own container
   name derived from *that service's* directory, not the repo root.

## Running it

```bash
bash "${CLAUDE_PLUGIN_ROOT}/skills/pg-up/pg-up.sh" -n <container_name> -d <db_name> -u <db_user> -p <db_pass> [-P <port>]
```

The script uses `docker`, or `podman` when Docker isn't installed (set `CONTAINER_CLI` to force
one). If the container already exists, `-d -u -p` are not required - the script reads the existing
container's config and reuses it as-is; pass only `-n`.

## After running

Report the connection string the script prints (`postgresql://user:***@localhost:port/dbname`) -
that's what goes into the project's `application.yml`/`.env`/`ConfigMap`. Don't print the real
password back in chat beyond what the script already masks.

## When the project's stack is already fully up

If the user asks to "start everything" or similar and the DB container is already running, don't
stop and ask what to do - just confirm it's up (the script no-ops cleanly) and move on to whatever
else in the stack still needs starting (app processes, other containers, etc.), doing that part
yourself rather than making the user run one-off docker commands.
