# Indomitus Compute Worker (v2.0)

Lightweight, zero-model-storage GPU compute worker & control panel for pooling spare GPU VRAM over LAN or Tailscale.

- **Zero AI models stored on your PC** (weights stream strictly in RAM/VRAM)
- **1-click OFF / 50% / 100% power switch** + automatic **75C / 80C thermal guard**
- **1-click Uninstaller** (`UNINSTALL-INDOMITUS-WORKER.bat`) removes everything cleanly

## Quick Install on Windows (NVIDIA GPU — 100% Full CUDA Speed)

1. Click the green **Code** button above -> **Download ZIP**, and extract it.
2. Double-click **`INSTALL-FULL-CUDA-ON-PC.bat`**, type `Y`, and press Enter.
   - Installs into `C:\IndomitusWorker\` and downloads the official `llama.cpp` `b13090` Windows CUDA 13.5 (RTX 50-Series Blackwell Ready) runtime (~730 MB).
3. Once it says `DONE`, open `C:\IndomitusWorker\` and double-click **`LAUNCH-WORKER-PANEL.bat`** (or **`start-david-worker.bat`** if Python 3 is not installed).
4. To remove completely at any time: double-click `C:\IndomitusWorker\UNINSTALL-INDOMITUS-WORKER.bat`.

## Security
The RPC server has no password, so the worker is locked down at the firewall: only this PC's local network and Tailscale (100.64.0.0/10) can reach ports 50052-50054. `secure-firewall.ps1` sets this up (one Windows admin prompt) and the launchers refuse to start the worker without it.

## Auto-update
`LAUNCH-WORKER-PANEL.bat` runs `update-worker.ps1` on every start: it pulls the latest worker files from this repo, keeps `.bak` copies, rolls back Python files that fail to compile, and falls back to the local copy when offline.
