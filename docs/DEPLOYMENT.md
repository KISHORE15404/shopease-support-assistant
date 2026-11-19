# Packaging and deployment

This is a fictional-data portfolio application, not a production customer-data
service. The [README](../README.md) describes the API and security boundaries.
No automated test suite is included.

## Local prerequisites

Use Python 3.11, or Docker Engine/Desktop with the Compose v2 plugin.
Windows containers are not supported: use Docker Desktop's Linux-container mode.
Docker must be running before invoking Compose. GNU Make is optional; every
target has a direct command below. Run commands from the project root.

The image installs CPU-only PyTorch before the pinned application requirements.
Builds require internet access to Debian, PyPI, and the PyTorch CPU wheel index.
Initial ingestion also downloads all-MiniLM-L6-v2 from Hugging Face.
Allow substantial disk space for image layers, model weights, and persistent data.
Dependency versions at the top level are pinned; transitive dependencies and
the Python base-image tag are not an immutable lock or image digest.

For the existing uv-created Windows environment (which has no pip):

```powershell
uv pip install --python .venv\Scripts\python.exe -r requirements-dev.txt
.\.venv\Scripts\python.exe -m ruff check app utils
.\.venv\Scripts\python.exe -m compileall -q app utils
node --check static/app.js
```

Node is optional and is used only for the JavaScript syntax check. Ruff and
compilation are static checks, not chatbot tests.

## Default Compose workflow

Copy the template only if you do not already have a local `.env`. Never overwrite
an existing file containing provider settings or secrets.

```powershell
Copy-Item .env.example .env
docker compose config --quiet
docker compose up --build --detach
docker compose ps
docker compose logs --tail 60 app
```

Compose reads `.env` for interpolation. It passes an explicit allowlist to the
application; it does not mount or copy `.env`. Default provider is `mock`, so no
paid LLM credential or Ollama service is required. Local data stays in Docker's
named `app-data` volume, not the repository's `data/` folder.

The app binds to port 8000 inside the container; the published host address is
loopback-only: **http://127.0.0.1:8000/**. Stop a local Python server first if it
already owns that port. Do not terminate unrelated processes. Alternatively edit
the published host port in Compose and browse that port.

Startup runs `utils.container_start`: ingestion completes before Uvicorn starts.
It rebuilds or reuses the fingerprinted policy collection on every start,
including after a new image ships changed policies. Startup fails with a safe
error if ingestion cannot complete. It does not silently serve an empty index.
Cached models and unchanged collections are reused. Cold model downloads may
take several minutes; the Docker health check has a five-minute grace period.

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
docker compose exec -T app python -m app.ingest status
docker compose exec -T app python -m app.ask "What is the return window?"
docker compose exec -T app python -m app.ingest ingest
docker compose down
```

`down` preserves named volumes and stored histories. `docker compose down --volumes`
**permanently deletes** the project's SQLite data, index, model cache, and any
active Ollama volume. Do not use it unless intentionally resetting disposable data.

Docker's liveness probe uses Python's standard library, no curl dependency, and
the configured `PORT`. `/health` does not validate retrieval/provider readiness;
use index status and an actual sourced chat for those checks. Probes consume the
same quota as other routes, so an exhausted quota can temporarily mark the
container unhealthy. No automatic restart policy is supplied.

### Optional Ollama

The optional service has no host-published port. It is available to the app only
on the Compose network. Provision its model explicitly:

```powershell
docker compose --profile ollama up --detach ollama
docker compose exec -T ollama ollama pull llama3.2
$env:LLM_PROVIDER = 'ollama'
docker compose --profile ollama up --build --detach app
```

Wait for Ollama to start before pulling; rerun the pull command if the service
is not ready. The app uses `http://ollama:11434` in Compose, not host localhost.
The image is CPU-capable; no GPU is required or configured. Inference can be slow
and needs additional RAM. The application timeout defaults to 30 seconds.
The initial model pull requires internet and may be large.

To return to mock and stop both services:

```powershell
$env:LLM_PROVIDER = 'mock'
docker compose up --detach app
docker compose --profile ollama down
```

Process environment values override `.env` interpolation. Clear or deliberately
set them before switching providers.

### OpenAI-compatible provider in Compose

Set `LLM_PROVIDER=openai_compatible`, `OPENAI_BASE_URL`, `OPENAI_MODEL`, and
`OPENAI_API_KEY` in your private `.env` or process environment, then recreate the
app with `docker compose up --detach app`. The base URL must include the API
prefix expected before `/chat/completions`, such as `https://api.openai.com/v1`.
Use an endpoint/model that returns the evidence-selector JSON contract described
in the README. There is no silent provider fallback. Credentialed requests can
incur charges.

Do not paste `docker compose config` output into tickets: resolved output may
contain provider/admin secrets. Use `docker compose config --quiet` for validation.

## Make shortcuts

Install GNU Make separately if desired. PowerShell users can run the direct
Python and Docker commands without Make.

| Target | Direct equivalent |
| --- | --- |
| `make run` | `python -m app` |
| `make ingest` | `python -m app.ingest ingest` |
| `make status` | `python -m app.ingest status` |
| `make up` | `docker compose up --build --detach` |
| `make down` | `docker compose --profile ollama down` |
| `make lint` | `python -m ruff check app utils` then `python -m compileall -q app utils` |

Use `make PYTHON=.venv/Scripts/python.exe lint` on Windows with GNU Make, or
`make PYTHON=.venv/bin/python lint` on Linux/macOS. Local `make run` does not ingest
automatically; run `make ingest` first. Container startup does ingest automatically.

## Render deployment

The checked-in [render.yaml](../render.yaml) describes a **paid** single Docker
web service with one persistent 5-GB disk and the OpenAI-compatible provider.
It requests the Standard plan for memory headroom; this is not a measured
capacity guarantee. Check current pricing and resource limits before deploying.
A free ephemeral instance is not suitable for retained SQLite sessions.

1. Put the project in your own Git repository and connect it to Render. The
   current source folder need not already be a Git checkout. Do not commit `.env`,
   `.venv`, `data/`, or secrets. Review private exercise documents before sharing
   repository access.
2. Create a Blueprint using `render.yaml`. Review the paid plan and disk before
   confirming creation. This operation is not performed by the assistant.
3. Supply `OPENAI_API_KEY` and a compatible `OPENAI_MODEL` in Render's secret
   environment settings. Change `OPENAI_BASE_URL` if using another provider.
   Render generates the administrative key; do not put its value in source.
4. Render builds the Dockerfile and uses its default command. `HOST=0.0.0.0`
   and `PORT=10000` bind the public platform port. The initial policy download
   and ingestion occur before HTTP starts. Inspect logs if startup is slow.
5. Confirm `/health`, `/`, `/docs`, and a sourced policy answer at the HTTPS URL.
   Rate an answer, refresh the page, and verify history. Restart the service
   and verify the same session again to exercise persistent storage.

Only `/app/data` persists across deploys: SQLite, Chroma, and the embedding cache
are all beneath it. Ensure the mounted disk is writable by UID/GID 10001, the
image's non-root user. If the platform mounts a root-owned disk, arrange ownership
through its supported administrative tooling before starting this image; do not
solve it by running the web server as root or granting world-writable permissions.

Use **one instance and one worker**. SQLite/Chroma live on local disk, and metrics
and quotas are process-local. Horizontal scaling requires different shared
storage and coordination; attaching the same data directory to concurrent app
replicas is not supported. A disk-attached service may have deployment downtime.
Changing the API provider does not move data or eliminate local embedding RAM.

The Blueprint leaves Uvicorn's forwarded-header trust unchanged. Behind a cloud
proxy, client IP attribution depends on the trusted peer configuration; users
may share one quota. Do not trust every forwarded address merely to bypass this.
Configure an audited trusted-proxy boundary before relying on per-user limits.

The app does not implement user authentication; session IDs are bearer
capabilities. Use fictional data, HTTPS, a private admin key, and restricted
repository access. Do not expose local exercise configurations to public users.
The image build context excludes private docs and all environment/data files.

Official provider references:
[Blueprint specification](https://render.com/docs/blueprint-spec),
[Docker services](https://render.com/docs/docker), and
[persistent disks](https://render.com/docs/disks).

## Backup, updates, and recovery

- Keep backups private. PII masking is heuristic; SQLite is not encrypted.
- Stop the service and back up the full data volume/disk together, or use
  database-aware backup tooling. Do not copy live SQLite/Chroma files and assume
  consistency. Platform snapshots have their own consistency limits.
- To update policies, edit `kb/`, rebuild/redeploy, and let startup ingestion
  activate the new fingerprint. Old collection generations remain until an
  operator prunes them safely; monitor disk growth.
- On a rollback, retain a compatible backup. No SQL schema migration framework
  exists; rolling back code does not automatically reverse stored schema changes.
- To start deliberately without reingestion, override the container command to
  `python -m utils.container_start --skip-ingest`. This requires an already
  compatible index for chat and may retain old policies. It is not the default.
- Model weights are downloaded at runtime and are not pinned to an upstream
  commit; use a controlled cache when comparing reproducible retrieval results.

## Verification limits

Local Python/JavaScript/configuration checks can validate source structure but
cannot prove a Linux image builds or a hosted service deploys. Record actual
Docker build/Compose checks and a live provider request when that infrastructure
is available. No container build, cloud provisioning, or paid provider call should
be inferred from the presence of these configuration files.
