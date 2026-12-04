# Scripts

Plain PowerShell 5.1 scripts — read them before running. None of them needs administrator
rights, changes system settings, or downloads and runs scripts from the internet.

| File | What it does |
|---|---|
| `..\install.bat` → `install.ps1` | Checks for Python 3.12+ and Node.js 20.19+ (does **not** install them). Creates `backend\.venv`, installs the pinned Python packages from PyPI as pre-built wheels only (`--only-binary=:all:`, so no package build code runs). Installs the frontend packages from npm exactly as listed in `package-lock.json` — npm checks each package against the lockfile's integrity hash — with install scripts disabled (`--ignore-scripts`), then builds the dashboard. Copies `.env.example` to `.env` if `.env` does not exist. `-Dev` also installs pytest and runs the tests; `-SkipFrontend` skips npm. |
| `..\start.bat` → `start.ps1` | Starts the server (`backend\.venv\Scripts\python.exe -m app`) on `127.0.0.1:8000` and opens the browser when it is ready. If the app is already running it just opens the browser. Ctrl+C stops the server (state is saved). `-NoBrowser` skips opening the browser. |
| `dev.ps1` | Development: backend with auto-reload in a second window plus the Vite dev server on `127.0.0.1:5173`. |
| `common.ps1` | Helper functions shared by the scripts (paths, reading `.env`, port and health checks). |

The `.bat` files call PowerShell with `-ExecutionPolicy Bypass -File …`, which applies only to
that one PowerShell process. To run a `.ps1` directly from a PowerShell prompt instead:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install.ps1
```

What gets created inside the project folder: `backend\.venv`, `frontend\node_modules`,
`frontend\dist`, `.env`, and at run time `data\paper_trading.db`, `data\backups`, `data\user`
and `logs`. To uninstall, delete the project folder.
