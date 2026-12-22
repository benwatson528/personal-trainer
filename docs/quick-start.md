# Quick start

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/personal-trainer        # or: .venv/bin/uvicorn app.api:create_app --factory
```

The service listens on `http://localhost:8000` and exposes an OpenAI-compatible endpoint:

```
POST /v1/chat/completions
GET  /v1/models
GET  /health
```

`src/` is on the path via the editable install, so `app.api` resolves without setting `PYTHONPATH`. For an unmanaged run:

```bash
PYTHONPATH=src .venv/bin/uvicorn "app.api:create_app" --factory --port 8000
```

Logs go to stdout and to `pt.log`, including per-call token usage and cost.

## Exposure and authentication

The service has **no authentication** and, by default, binds `0.0.0.0:8000`. Anyone who can reach the port can spend your `OPENROUTER_API_KEY` and, through the tool loop, read and write your entire Google Drive (the OAuth token carries full Drive scope). Bind it to localhost with `PT_HOST=127.0.0.1` when nothing else needs to reach it, and put it behind an authenticating reverse proxy before exposing it on a network. The default stays open because the bundled `start-services.sh` runs Open WebUI in Docker, which reaches the host over the Docker bridge.

## Open WebUI

Start the stack with `./start-services.sh` (Docker Desktop must be running). It starts the `open-webui` container on port 3000 and the PT API on port 8000.

In Open WebUI, add an OpenAI-compatible API connection with model `personal-trainer`. Because Open WebUI itself runs in Docker, the URL is:

```
http://host.docker.internal:8000/v1
```

Use `http://localhost:8000/v1` instead only if your Open WebUI container is configured to share the host network. Check with `curl http://localhost:8000/health`.

## OpenRouter

```bash
export OPENROUTER_API_KEY=sk-or-...
```

The model is configurable via `config/config.yaml` (`llm.model`) — currently `~anthropic/claude-haiku-latest` (OpenRouter's default-variant alias, so it tracks the latest Haiku without pin updates; use an explicit version like `anthropic/claude-haiku-5.5` to pin). `price_in`/`price_out` are used only to log cost, never to route.
