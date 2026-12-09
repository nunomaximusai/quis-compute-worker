#!/usr/bin/env python3
"""QuisVRAM - Portable GPU VRAM Monitor & Auto-Unloader Guard (stdlib only).

Works on both AMD Radeon (Windows PerfCounters / WMI fallback) and NVIDIA
(nvidia-smi) workstations without external Python dependencies.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

SUPPORTED_MODES = ("qwen14b", "lmstudio", "flux", "blender", "clean")
AMD_7900XT_FALLBACK_MB = 20480.0
WMI_4GB_CAP_BYTES = 4293918720  # 4 GiB - 1 MiB signed/unsigned 32-bit WMI cap

PROTECTED_PROCESS_TOKENS = (
    "svchost",
    "dwm.exe",
    "explorer.exe",
    "csrss",
    "wininit",
    "services",
    "lsass",
    "chrome.exe",
    "msedge.exe",
    "firefox.exe",
    "brave.exe",
    "opera.exe",
    "parsecd",
    "pservice",
    "parsec",
    "quis-hud",
    "quis-link",
    "vram_guard.py",
)

STUDIO_PYTHON_TOKENS = (
    "torch",
    "flux",
    "comfyui",
    "diffusers",
    "ai-toolkit",
    "ai_toolkit",
)


def _run_cmd(cmd: list[str], timeout: float = 8.0) -> tuple[int, str, str]:
    """Run a subprocess safely without spawning a console window on Windows."""
    kwargs: dict = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": timeout,
    }
    if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW"):
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    try:
        proc = subprocess.run(cmd, **kwargs)
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, "", str(exc)


def _is_protected(name: str, cmdline: str) -> bool:
    hay = f"{name} {cmdline}".lower()
    return any(tok in hay for tok in PROTECTED_PROCESS_TOKENS)


def _classify_gpu_proc(name: str, cmdline: str) -> str | None:
    nl = (name or "").lower()
    cl = (cmdline or "").lower()
    if _is_protected(nl, cl):
        return None
    if "llama-server" in nl:
        return "llama-server"
    if "ollama" in nl:
        return "ollama"
    if "lm studio" in nl or nl in ("lmstudio.exe", "lms.exe"):
        return "lmstudio"
    if "blender" in nl:
        return "blender"
    if "python" in nl and any(tok in cl for tok in STUDIO_PYTHON_TOKENS):
        return "python-gpu"
    return None


def _list_windows_gpu_procs() -> list[dict]:
    """Query Win32_Process via PowerShell to detect running GPU-heavy studio processes."""
    ps_script = (
        "$ErrorActionPreference='SilentlyContinue';"
        "Get-CimInstance Win32_Process | "
        "Where-Object { $_.Name -match 'llama-server|ollama|lm studio|lmstudio|lms\\.exe|blender|python' } | "
        "Select-Object ProcessId,Name,CommandLine | ConvertTo-Json -Compress"
    )
    rc, out, _ = _run_cmd(["powershell", "-NoProfile", "-Command", ps_script], timeout=8.0)
    if rc != 0 or not out.strip():
        return []
    try:
        raw = json.loads(out)
    except json.JSONDecodeError:
        return []
    rows = raw if isinstance(raw, list) else [raw]
    procs = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = str(row.get("Name") or "")
        cmdline = str(row.get("CommandLine") or "")
        cat = _classify_gpu_proc(name, cmdline)
        if not cat:
            continue
        procs.append(
            {
                "pid": int(row.get("ProcessId") or 0),
                "name": name,
                "category": cat,
                "cmdline": cmdline[:180],
            }
        )
    return procs


def _list_posix_gpu_procs() -> list[dict]:
    """Fallback process scan for non-Windows hosts."""
    rc, out, _ = _run_cmd(["ps", "-eo", "pid=,comm=,args="], timeout=5.0)
    if rc != 0:
        return []
    procs = []
    for line in out.splitlines():
        parts = line.strip().split(None, 2)
        if len(parts) < 2:
            continue
        pid_s, name = parts[0], parts[1]
        cmdline = parts[2] if len(parts) > 2 else name
        cat = _classify_gpu_proc(name, cmdline)
        if not cat:
            continue
        try:
            pid = int(pid_s)
        except ValueError:
            pid = 0
        procs.append({"pid": pid, "name": name, "category": cat, "cmdline": cmdline[:180]})
    return procs


def _list_gpu_procs() -> list[dict]:
    if os.name == "nt":
        return _list_windows_gpu_procs()
    return _list_posix_gpu_procs()


def _query_nvidia_vram() -> dict:
    """Query NVIDIA GPU VRAM, temperature, and utilization via nvidia-smi."""
    rc, out, err = _run_cmd(
        [
            "nvidia-smi",
            "--query-gpu=name,memory.used,memory.total,temperature.gpu,utilization.gpu",
            "--format=csv,noheader,nounits",
        ],
        timeout=6.0,
    )
    if rc != 0 or not out.strip():
        return {
            "ok": False,
            "vendor": "NVIDIA",
            "gpu_name": "NVIDIA GPU",
            "used_mb": 0.0,
            "total_mb": 0.0,
            "used_gb": 0.0,
            "total_gb": 0.0,
            "used_pct": 0.0,
            "temp_c": None,
            "utilization_pct": None,
            "active_gpu_procs": _list_gpu_procs(),
            "error": err.strip() or "nvidia-smi failed",
        }

    names = []
    used_mb = 0.0
    total_mb = 0.0
    temps = []
    utils = []

    for line in out.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 5:
            continue
        names.append(parts[0])
        try:
            used_mb += float(parts[1])
        except ValueError:
            pass
        try:
            total_mb += float(parts[2])
        except ValueError:
            pass
        try:
            temps.append(float(parts[3]))
        except ValueError:
            pass
        try:
            utils.append(float(parts[4]))
        except ValueError:
            pass

    used_pct = round((used_mb / total_mb) * 100.0, 1) if total_mb > 0 else 0.0
    return {
        "ok": True,
        "vendor": "NVIDIA",
        "gpu_name": " + ".join(names) if names else "NVIDIA GPU",
        "used_mb": round(used_mb, 1),
        "total_mb": round(total_mb, 1),
        "used_gb": round(used_mb / 1024.0, 2),
        "total_gb": round(total_mb / 1024.0, 2),
        "used_pct": used_pct,
        "temp_c": round(max(temps), 1) if temps else None,
        "utilization_pct": round(max(utils), 1) if utils else None,
        "active_gpu_procs": _list_gpu_procs(),
    }


def _query_windows_amd_vram() -> dict:
    """Query AMD/Windows GPU dedicated VRAM via PerfCounter + WMI fallback."""
    ps_script = (
        "$ErrorActionPreference='SilentlyContinue';"
        "$samples=(Get-Counter '\\GPU Adapter Memory(*)\\Dedicated Usage').CounterSamples;"
        "$used=0; foreach($s in $samples){ $used += [double]$s.CookedValue };"
        "$gpus=Get-CimInstance Win32_VideoController | Select-Object Name,AdapterRAM;"
        "$procs=Get-CimInstance Win32_Process | "
        "Where-Object { $_.Name -match 'llama-server|ollama|lm studio|lmstudio|lms\\.exe|blender|python' } | "
        "Select-Object ProcessId,Name,CommandLine;"
        "@{used_bytes=$used; gpus=@($gpus); procs=@($procs)} | ConvertTo-Json -Depth 4 -Compress"
    )
    rc, out, err = _run_cmd(["powershell", "-NoProfile", "-Command", ps_script], timeout=10.0)
    if rc != 0 or not out.strip():
        return {
            "ok": False,
            "vendor": "AMD",
            "gpu_name": "AMD Radeon RX 7900 XT",
            "used_mb": 0.0,
            "total_mb": AMD_7900XT_FALLBACK_MB,
            "used_gb": 0.0,
            "total_gb": round(AMD_7900XT_FALLBACK_MB / 1024.0, 2),
            "used_pct": 0.0,
            "temp_c": None,
            "active_gpu_procs": [],
            "error": err.strip() or "PowerShell GPU counter query failed",
        }

    try:
        data = json.loads(out)
    except json.JSONDecodeError as exc:
        return {
            "ok": False,
            "vendor": "AMD",
            "gpu_name": "AMD Radeon RX 7900 XT",
            "used_mb": 0.0,
            "total_mb": AMD_7900XT_FALLBACK_MB,
            "used_gb": 0.0,
            "total_gb": round(AMD_7900XT_FALLBACK_MB / 1024.0, 2),
            "used_pct": 0.0,
            "temp_c": None,
            "active_gpu_procs": [],
            "error": f"Invalid GPU counter JSON: {exc}",
        }

    used_bytes = float(data.get("used_bytes") or 0.0)
    used_mb = round(used_bytes / (1024.0 * 1024.0), 1)

    gpus = data.get("gpus") or []
    if isinstance(gpus, dict):
        gpus = [gpus]

    primary_gpu_name = "AMD Radeon RX 7900 XT"
    detected_total_mb = 0.0
    wmi_capped = False

    for g in gpus:
        if not isinstance(g, dict):
            continue
        name = str(g.get("Name") or "")
        nl = name.lower()
        if any(skip in nl for skip in ("parsec", "virtual", "basic display")):
            continue
        ram_bytes = int(g.get("AdapterRAM") or 0)
        if "7900" in nl or "radeon rx" in nl or ram_bytes >= WMI_4GB_CAP_BYTES:
            primary_gpu_name = name or primary_gpu_name
            if ram_bytes <= WMI_4GB_CAP_BYTES:
                wmi_capped = True
                detected_total_mb = AMD_7900XT_FALLBACK_MB
            else:
                detected_total_mb = round(ram_bytes / (1024.0 * 1024.0), 1)
            break

    if detected_total_mb <= 0.0:
        detected_total_mb = AMD_7900XT_FALLBACK_MB
        wmi_capped = True

    procs_raw = data.get("procs") or []
    if isinstance(procs_raw, dict):
        procs_raw = [procs_raw]
    active_procs = []
    for row in procs_raw:
        if not isinstance(row, dict):
            continue
        name = str(row.get("Name") or "")
        cmdline = str(row.get("CommandLine") or "")
        cat = _classify_gpu_proc(name, cmdline)
        if not cat:
            continue
        active_procs.append(
            {
                "pid": int(row.get("ProcessId") or 0),
                "name": name,
                "category": cat,
                "cmdline": cmdline[:180],
            }
        )

    used_pct = round(min(100.0, (used_mb / detected_total_mb) * 100.0), 1) if detected_total_mb > 0 else 0.0
    return {
        "ok": True,
        "vendor": "AMD",
        "gpu_name": primary_gpu_name,
        "used_mb": used_mb,
        "total_mb": round(detected_total_mb, 1),
        "used_gb": round(used_mb / 1024.0, 2),
        "total_gb": round(detected_total_mb / 1024.0, 2),
        "used_pct": used_pct,
        "temp_c": None,
        "wmi_4gb_fallback_used": wmi_capped,
        "active_gpu_procs": active_procs,
    }


def get_vram_status() -> dict:
    """Inspect live GPU VRAM usage and active studio AI/GPU processes."""
    if shutil.which("nvidia-smi"):
        return _query_nvidia_vram()
    if os.name == "nt":
        return _query_windows_amd_vram()
    return {
        "ok": False,
        "vendor": "UNKNOWN",
        "gpu_name": "Unknown GPU",
        "used_mb": 0.0,
        "total_mb": 0.0,
        "used_gb": 0.0,
        "total_gb": 0.0,
        "used_pct": 0.0,
        "temp_c": None,
        "active_gpu_procs": _list_gpu_procs(),
        "error": "Neither nvidia-smi nor Windows PerfCounters available",
    }


def _find_lms_cli() -> str | None:
    found = shutil.which("lms")
    if found:
        return found
    home = Path.home()
    candidates = [
        home / ".lmstudio" / "bin" / "lms.exe",
        home / ".cache" / "lm-studio" / "bin" / "lms.exe",
        home / ".lmstudio" / "bin" / "lms",
    ]
    for cand in candidates:
        if cand.exists():
            return str(cand)
    return None


def _stop_llama_server(procs: list[dict], dry_run: bool) -> list[dict]:
    actions = []
    llama_procs = [p for p in procs if p.get("category") == "llama-server"]
    if not llama_procs:
        return actions
    pids = [p["pid"] for p in llama_procs if p.get("pid")]
    if dry_run:
        actions.append({"action": "stop_llama_server", "status": "dry_run", "pids": pids})
        return actions
    if os.name == "nt":
        rc, out, err = _run_cmd(["taskkill", "/IM", "llama-server.exe", "/F"], timeout=6.0)
    else:
        rc, out, err = _run_cmd(["pkill", "-f", "llama-server"], timeout=6.0)
    actions.append(
        {
            "action": "stop_llama_server",
            "status": "stopped" if rc == 0 else "attempted",
            "pids": pids,
            "detail": (out or err).strip()[:160],
        }
    )
    return actions


def _unload_lmstudio(dry_run: bool) -> list[dict]:
    lms_cli = _find_lms_cli()
    if not lms_cli:
        return []
    if dry_run:
        return [{"action": "lms_unload_all", "status": "dry_run", "cli": lms_cli}]
    rc, out, err = _run_cmd([lms_cli, "unload", "--all"], timeout=10.0)
    return [
        {
            "action": "lms_unload_all",
            "status": "ok" if rc == 0 else "non_fatal_error",
            "cli": lms_cli,
            "detail": (out or err).strip()[:160],
        }
    ]


def _unload_ollama_models(procs: list[dict], dry_run: bool) -> list[dict]:
    ollama_cli = shutil.which("ollama")
    ollama_running = any(p.get("category") == "ollama" for p in procs)
    if not ollama_cli or not ollama_running:
        return []

    rc, out, err = _run_cmd([ollama_cli, "ps"], timeout=6.0)
    if rc != 0:
        return [
            {
                "action": "ollama_ps",
                "status": "non_fatal_error",
                "detail": (err or out).strip()[:160],
            }
        ]

    models = []
    for idx, line in enumerate(out.splitlines()):
        stripped = line.strip()
        if not stripped:
            continue
        if idx == 0 and stripped.upper().startswith("NAME"):
            continue
        model_name = stripped.split()[0]
        if model_name:
            models.append(model_name)

    if not models:
        return [{"action": "ollama_ps", "status": "none_loaded"}]

    actions = []
    for model_name in models:
        if dry_run:
            actions.append({"action": "ollama_stop", "model": model_name, "status": "dry_run"})
        else:
            s_rc, s_out, s_err = _run_cmd([ollama_cli, "stop", model_name], timeout=8.0)
            actions.append(
                {
                    "action": "ollama_stop",
                    "model": model_name,
                    "status": "ok" if s_rc == 0 else "non_fatal_error",
                    "detail": (s_out or s_err).strip()[:160],
                }
            )
    return actions


def prepare_vram(target_mode: str, dry_run: bool = False) -> dict:
    """Safely unload conflicting studio AI/GPU workloads before launching a target mode."""
    mode = (target_mode or "").strip().lower()
    if mode not in SUPPORTED_MODES:
        return {
            "ok": False,
            "error": f"Unsupported mode '{target_mode}'. Supported: {', '.join(SUPPORTED_MODES)}",
            "target_mode": mode,
            "dry_run": dry_run,
            "actions": [],
        }

    vram_before = get_vram_status()
    procs = vram_before.get("active_gpu_procs") or []
    actions: list[dict] = []

    if mode != "qwen14b":
        actions.extend(_stop_llama_server(procs, dry_run=dry_run))

    if mode != "lmstudio":
        actions.extend(_unload_lmstudio(dry_run=dry_run))

    actions.extend(_unload_ollama_models(procs, dry_run=dry_run))

    mutated = not dry_run and any(
        a.get("status") in ("stopped", "ok") and a.get("action") != "ollama_ps" for a in actions
    )
    if mutated:
        time.sleep(1.0)
        vram_after = get_vram_status()
    else:
        vram_after = vram_before

    freed_mb = round(max(0.0, float(vram_before.get("used_mb", 0.0)) - float(vram_after.get("used_mb", 0.0))), 1)
    return {
        "ok": True,
        "target_mode": mode,
        "dry_run": dry_run,
        "actions": actions,
        "vram_before": vram_before,
        "vram_after": vram_after,
        "freed_mb": freed_mb,
    }


def _find_notify_script() -> Path | None:
    env_path = os.environ.get("QUIS_NOTIFY_SCRIPT", "").strip()
    candidates = []
    if env_path:
        candidates.append(Path(env_path))
    here = Path(__file__).resolve()
    # Standard D:\tools\quis-vram\vram_guard.py -> D:\projects\quis-link\notify.py
    if len(here.parents) >= 3:
        candidates.append(here.parents[2] / "projects" / "quis-link" / "notify.py")
    candidates.append(Path(r"D:\projects\quis-link\notify.py"))
    for cand in candidates:
        if cand.exists():
            return cand
    return None


def check_vram_alert() -> dict:
    """Check VRAM usage/temperature thresholds and push a QuisLink Telegram alert if exceeded."""
    status = get_vram_status()
    used_pct = float(status.get("used_pct") or 0.0)
    temp_c = status.get("temp_c")

    reasons = []
    if used_pct >= 90.0:
        reasons.append(f"VRAM usage high ({used_pct:.1f}% >= 90%)")
    if temp_c is not None and float(temp_c) >= 82.0:
        reasons.append(f"GPU temp high ({float(temp_c):.1f}C >= 82C)")

    alert_triggered = bool(reasons)
    notify_sent = False
    notify_detail = ""

    if alert_triggered:
        notify_script = _find_notify_script()
        if notify_script:
            title = f"QuisVRAM Alert ({status.get('vendor', 'GPU')}): {', '.join(reasons)}"
            body = (
                f"GPU: {status.get('gpu_name')} | "
                f"VRAM: {status.get('used_gb')} / {status.get('total_gb')} GB ({used_pct:.1f}%) | "
                f"Temp: {temp_c if temp_c is not None else 'N/A'}C | "
                f"Active Procs: {len(status.get('active_gpu_procs') or [])}"
            )
            rc, out, err = _run_cmd(
                [sys.executable, str(notify_script), "--type", "alert", "--title", title, "--body", body],
                timeout=8.0,
            )
            notify_sent = rc == 0
            notify_detail = (out or err).strip()[:200]
        else:
            notify_detail = "notify.py not present on this host (skipped)"

    return {
        "ok": True,
        "alert_triggered": alert_triggered,
        "reasons": reasons,
        "notify_sent": notify_sent,
        "notify_detail": notify_detail,
        "vram": status,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="QuisVRAM - Portable GPU VRAM Guard & Monitor")
    parser.add_argument("--status", action="store_true", help="Print live GPU VRAM & process status as JSON")
    parser.add_argument(
        "--prepare",
        choices=SUPPORTED_MODES,
        help="Safely unload conflicting studio AI/GPU workloads for target mode",
    )
    parser.add_argument("--dry-run", action="store_true", help="Simulate --prepare without killing/unloading processes")
    parser.add_argument(
        "--check-alert",
        action="store_true",
        help="Check VRAM >= 90%% or Temp >= 82C and push QuisLink Telegram alert if notify.py exists",
    )
    args = parser.parse_args(argv)

    if args.prepare:
        res = prepare_vram(args.prepare, dry_run=args.dry_run)
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1

    if args.check_alert:
        res = check_vram_alert()
        print(json.dumps(res, indent=2))
        return 0

    res = get_vram_status()
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
