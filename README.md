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
