# Run the chatbot platform on your Windows PC

Everything runs on your machine: the database, the chat API, the demo website with the
chat widget, and the AI models (through Ollama). No cloud account or API key is needed.

## 1. Install two things (once)

| What | Why | Get it |
| --- | --- | --- |
| **Docker Desktop** | runs Postgres, the API and the demo site | https://www.docker.com/products/docker-desktop/ (keep the default WSL 2 backend, then start it once) |
| **Ollama** (recommended) | runs the AI models natively, using your GPU if you have one | https://ollama.com/download |

Ollama is optional: without it the script runs Ollama inside Docker (CPU only, slower).

Hardware: 16 GB of RAM is comfortable. About 10 GB of free disk for images and models.

## 2. Start it

Open the project folder in File Explorer and double-click **`start-chatbot.cmd`**.

Or, in PowerShell from the project folder:

```powershell
powershell -ExecutionPolicy Bypass -File .\chatbot.ps1 start
```

The first start takes 5 to 20 minutes (image builds and a ~4 GB model download). Later
starts take seconds. When it finishes, your browser opens **http://localhost:8080**: click
the chat bubble in the bottom-right corner and ask, for example, "What is your return
policy?" The first answer is slower while Ollama loads the model into memory.

What `start` does for you:

1. Checks Docker Desktop (starts it if it is installed but closed) and Compose 2.20+.
2. Creates `.env` from `.env.example` with a random `SESSION_SECRET`, and picks the chat
   model for your PC: `qwen3:8b` with an NVIDIA GPU of 8 GB or more, otherwise `qwen3:4b-q4_K_M`.
3. Checks Ollama (starts it if needed) and downloads the missing models with a progress bar.
4. Checks that ports 8000 and 8080 are free.
5. Builds and starts the containers, indexes the demo website, waits for the API to be
   ready, and opens the browser.

Running `start` again is safe: it only does what is missing.

## 3. Everyday commands

Run these from the project folder (prefix with `powershell -ExecutionPolicy Bypass -File`
if PowerShell refuses to run scripts, see Troubleshooting).

| Command | What it does |
| --- | --- |
| `.\chatbot.ps1 start` | start everything (double-click: `start-chatbot.cmd`) |
| `.\chatbot.ps1 stop` | stop; your data and models are kept (double-click: `stop-chatbot.cmd`) |
| `.\chatbot.ps1 status` | containers, Ollama and API health |
| `.\chatbot.ps1 logs chat-api` | follow a service's logs (Ctrl+C to leave) |
| `.\chatbot.ps1 reindex` | re-crawl the demo site after you change pages or the manifest |
| `.\chatbot.ps1 start -Model qwen3:8b` | switch the chat model (any Ollama chat model with tool calling) |
| `.\chatbot.ps1 start -ContainerOllama` | run Ollama inside Docker instead of on Windows |
| `.\chatbot.ps1 test` | lint + the whole Python test suite, in Docker |
| `.\chatbot.ps1 native` | run everything without Docker (see section 6) |
| `.\chatbot.ps1 reset` | delete the database and start from scratch (asks first) |
| `.\chatbot.ps1 help` | full help |

Addresses while it runs (only reachable from your own PC):

- Demo website with the widget: http://localhost:8080
- Chat API: http://localhost:8000, interactive docs at http://localhost:8000/docs
- Health: http://localhost:8000/readyz

## 4. Make it yours

- **Bot name, colour, greeting, allowed sites, links:** edit `tenants/demo-store.yaml`, then
  `.\chatbot.ps1 start` (the API reloads manifests on restart).
- **Answer from your own pages:** the demo website is Fern & Fire Pizzeria, a fictional
  wood-fired pizzeria (menu, prices, pickup and delivery, and a test order system at `/order` that keeps
  orders in the browser only). It is a React app in `apps/demo-site/`: pages are in
  `src/pages/`, the menu in `src/data/menu.ts`, the rules in `src/data/business.ts`. Add a
  page to `src/routes.ts` and `public/sitemap.xml`, then `.\chatbot.ps1 start` (rebuilds the site)
  followed by `.\chatbot.ps1 reindex`.
- **Answer from a real website:** point `skills.site_search.sources` in the manifest at
  that site's `sitemap.xml`, set `page_navigator.links`, and run `.\chatbot.ps1 reindex`.
- **Embed the widget in another local page:** add its origin (for example
  `http://localhost:3000`) to `allowed_origins`, restart, and include:

  ```html
  <script src="http://localhost:8080/widget/widget.js"
          data-widget-key="pk_demo_store_0123456789abcdef"
          data-api-url="http://localhost:8000" defer></script>
  ```

## 5. Developer mode (optional, hot reload)

For editing the Python code without rebuilding images. Needs **uv** as well:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Then, in a new terminal:

```powershell
.\chatbot.ps1 dev
```

Postgres (published on `127.0.0.1:5433`) and the demo site stay in Docker; the chat API
and the ingestion run natively with uv (it installs Python 3.12 by itself) and the API
restarts when you save a file under `services\` or a layer folder (`presentation\`,
`application\`, `domain\`, `infrastructure\`). Ctrl+C stops the API;
`.\chatbot.ps1 stop` stops the rest. For widget hot reload, in a second terminal:
`cd apps\widget; npm install; npm run dev` (needs Node 22) and open http://localhost:5173.

## 6. Run without Docker (optional)

`.\chatbot.ps1 native` runs everything directly on Windows. Install these first:

| What | Notes |
| --- | --- |
| **Ollama** | https://ollama.com/download |
| **uv** | `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 \| iex"` |
| **Node.js 22** | https://nodejs.org |
| **PostgreSQL 16** | https://www.postgresql.org/download/windows/ (remember the `postgres` password) |
| **pgvector** | No Windows installer: build it once (below), or use Postgres in WSL instead |

Building pgvector needs Visual Studio Build Tools with the C++ workload. In an
**administrator** "x64 Native Tools Command Prompt for VS":

```cmd
set "PGROOT=C:\Program Files\PostgreSQL\16"
cd %TEMP%
git clone --branch v0.8.0 https://github.com/pgvector/pgvector.git
cd pgvector
nmake /F Makefile.win
nmake /F Makefile.win install
```

Alternative: Postgres in WSL (Ubuntu): `sudo apt install postgresql-16 postgresql-16-pgvector`,
then `sudo -u postgres psql -c "ALTER USER postgres PASSWORD 'pick-one'"`. Windows reaches it on
`localhost:5432`.

Then run `.\chatbot.ps1 native`. The first time, it asks for the `postgres` password and saves
it in `.env` as `NATIVE_PG_PASSWORD`. If Postgres is not on `localhost:5432` or your superuser is
not `postgres`, set `NATIVE_PG_HOST`, `NATIVE_PG_PORT` and `NATIVE_PG_USER` in `.env`. It then:

1. creates the non-superuser `chatbot_app` role and the `chatbot` and `chatbot_test`
   databases, then the tables and row-level-security policies;
2. builds the widget and serves the demo site on http://localhost:8080
   (`infra/native/serve_site.py`, which behaves like the nginx config);
3. indexes the demo site and runs the API on http://localhost:8000 in this window.

Ctrl+C (or `.\chatbot.ps1 stop` from another window) stops the API and the site. To pick up
edited pages or a changed manifest, run `.\chatbot.ps1 native` again: it re-indexes, and only
changed pages are re-embedded. Ports 8000 and 8080 must be free, so stop the Docker setup first.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| "running scripts is disabled on this system" | Use `start-chatbot.cmd`, or `powershell -ExecutionPolicy Bypass -File .\chatbot.ps1 start`. To allow your own scripts permanently: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`. |
| "Docker did not become ready" | Open Docker Desktop and wait until it says "Engine running". If it asks to install or update WSL, run `wsl --update` in an admin PowerShell and reboot. |
| `ollama-pull` says it can't reach Ollama | Check Ollama runs (`ollama list`). If it does, set the Windows environment variable `OLLAMA_HOST=0.0.0.0`, quit Ollama from the tray and start it again. Or use `-ContainerOllama`. |
| "Port 8000/8080 is already used by ..." | Close that program, or change the left-hand port in `docker-compose.yml` (and the URLs in the manifest, `apps/demo-site/public/sitemap.xml` and the widget tag in `apps/demo-site/index.html`). |
| Answers are very slow | Run `.\chatbot.ps1 status` and check the GPU lines: both models should be "100% on the GPU". If not, use the smaller model: `.\chatbot.ps1 start -Model qwen3:4b-q4_K_M`. A native Ollama install uses an NVIDIA GPU automatically. |
| Answers start with "Okay, the user is asking..." | The chat model is a thinking-only model (for example plain `qwen3:4b`). Use `qwen3:4b-q4_K_M` or `qwen3:8b`. |
| The bot says it doesn't know | Run `.\chatbot.ps1 reindex` and check it reports `"failures": []`. |
| Anything else | `.\chatbot.ps1 status`, then `.\chatbot.ps1 logs chat-api` or `logs ingest`. |

To remove everything: `.\chatbot.ps1 reset`, then delete the folder. Models pulled into
the Windows Ollama stay there (`ollama rm qwen3:4b-q4_K_M bge-m3` removes them).
