# Installing JARVIS

JARVIS runs on one Windows PC for one owner. Everything (web app, API, database, cache, models) listens on
`127.0.0.1` only. These steps were last run on Windows 11 with the versions below; other systems are not tested.

## 1. Requirements

| Tool | Version used | Needed for |
|---|---|---|
| Windows | 11 | the scripts are PowerShell; the Desktop Agent uses Windows UI Automation |
| Docker Desktop | 4.x | PostgreSQL 17 + pgvector and Redis 7.4 |
| Python | 3.11 (`py -3.11`) | the API |
| Node.js | 24 | the web app, desktop shell and phone app |
| Git | any recent | cloning |
| Ollama (optional) | any recent | free local AI models and memory embeddings |

About 6 GB of disk for dependencies, plus about 210 MB if you download the voice models, plus your Ollama
models. 8 GB of RAM works but is slow when Docker, the API, the web app and a local model all run at once.

## 2. Install

```powershell
git clone https://github.com/shreya28/jarvis.git
cd jarvis
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
```

`setup.ps1`:

1. creates `.env` from `.env.example` with new random secrets (it keeps an existing `.env`);
2. starts PostgreSQL and Redis with Docker Compose (Docker Desktop must be running);
3. creates `apps/api/.venv` and installs the API;
4. applies the database migrations (`alembic upgrade head`);
5. installs the web app's packages.

## 3. Start

```powershell
powershell -ExecutionPolicy Bypass -File scripts\dev.ps1
```

This opens two PowerShell windows: the API on port 8040 and the web app on port 3040. Open
<http://127.0.0.1:3040> and create the owner account. Only the first account can register; later sign-ups are
refused unless you set `JARVIS_ALLOW_REGISTRATION=true`.

To stop JARVIS, close those two windows. The database keeps running in Docker; stop it with
`docker stop jarvis-postgres jarvis-redis` (your data stays in the Docker volume).

## 4. Optional parts

| Part | How |
|---|---|
| Local AI models | Install Ollama, then `ollama pull granite4.1:3b` (or any chat model) and `ollama pull nomic-embed-text:v1.5` for memory search |
| Cloud AI models | Put your own key in `.env` (`GEMINI_API_KEY`, `OPENROUTER_API_KEY` or `XAI_API_KEY`) and restart the API |
| Voice | In `apps/api`: `.venv\Scripts\pip install -e ".[voice]"`, then `.venv\Scripts\python -m jarvis.modules.voice download` |
| Browser Agent | In `apps/api`: `.venv\Scripts\python -m playwright install chromium` |
| Desktop app | In `apps/desktop`: `npm ci` then `npm start` (with JARVIS already running) |
| Phone app | See [apps/mobile/README.md](../apps/mobile/README.md); Android only |
| Gmail, Calendar, GitHub, Swiggy | See the [user guide](USER_GUIDE.md); each needs your own account and consent |

## 5. Run everything in Docker (optional)

```powershell
docker compose -f infra/docker/compose.yaml --env-file .env --profile app up -d --build
```

This builds and runs the API and web app as containers next to the database. Voice, the Desktop Agent and the
workspace command runner need the native Windows setup above.

## 6. Check the install

```powershell
powershell -ExecutionPolicy Bypass -File scripts\test-all.ps1
```

This runs the same lint, type, unit and integration checks as CI (it takes several minutes and uses the separate
`jarvis_test` database, so your data is not touched). `GET http://127.0.0.1:8040/health/ready` should answer
`{"status": "ok"}` while JARVIS is running.

## 7. Updating

```powershell
git pull
cd apps\api; .venv\Scripts\pip install -e ".[dev]"; .venv\Scripts\python -m alembic upgrade head; cd ..\..
cd apps\web; npm ci; cd ..\..
```

Take a backup first (`scripts\backup.ps1`, see the [user guide](USER_GUIDE.md#backups)).

## 8. Uninstalling

Stop JARVIS, then `docker compose -f infra/docker/compose.yaml --env-file .env down`. Add `-v` only if you
also want to **delete the database volume and everything JARVIS stored** (this cannot be undone; take a backup
first). Then delete the folder.
