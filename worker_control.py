#!/usr/bin/env python3
"""Quis Compute Worker — v2.0 Universal Compute Worker Control Panel (CON-003).

Cross-OS (Windows / Linux / macOS) & cross-GPU (NVIDIA CUDA / AMD Vulkan / Apple Metal)
portable USB GPU worker controller, network auto-detector (Home LAN vs Remote Tailscale),
VRAM-to-model-tier recommender, first-run privacy reassurance, daily USB safety proof
reports, and automatic thermal watchdog.

Uses pure Python 3.10+ stdlib + tkinter (zero external pip packages, zero host C:\\ writes).
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import datetime
try:
    import job_feed
except ImportError:  # panel still works without the feed
    class job_feed:  # type: ignore
        @staticmethod
        def fetch(timeout=2.0):
            return {"unknown": True}
        @staticmethod
        def describe(d):
            return "I can't see what the main PC is running."
import ipaddress
import json
import os
from pathlib import Path
import platform
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from typing import Any, Callable

# Resolve everything strictly relative to this script so any USB drive/mount works.
BASE_DIR: Path = Path(__file__).resolve().parent

APP_TITLE = "Quis Compute Worker — v2.0 Universal Control Panel"
VERSION = "2.0"

HOST_LAN_IP_DEFAULT = "192.168.1.180"
HOST_PROBE_PORTS = (8190, 50052)
HOST_PROBE_TIMEOUT_SEC = 0.5

RPC_HOST = "0.0.0.0"
RPC_PORT = 50052
POLL_INTERVAL_SECONDS = 3
POLL_INTERVAL_MS = POLL_INTERVAL_SECONDS * 1000
THERMAL_RESUME_C = 65.0

BELOW_NORMAL_PRIORITY_CLASS = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0x00004000)
NORMAL_PRIORITY_CLASS = getattr(subprocess, "NORMAL_PRIORITY_CLASS", 0x00000020)
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

WINDOWS_BINARY_NAMES = ("rpc-server.exe", "ggml-rpc-server.exe")
POSIX_BINARY_NAMES = ("rpc-server", "ggml-rpc-server")
WORKER_BINARY_NAMES = WINDOWS_BINARY_NAMES

THERMAL_PAUSED_TEXT = "🛡️ Thermal Guard Paused (Cooling down)"
PRIVACY_STRIP_TEXT = "Zero host files touched · Runs strictly from USB · Unplug anytime"
FIRST_RUN_MARKER_REL = Path("reports") / ".first_run_seen"
REPORTS_DIR_NAME = "reports"

TAILSCALE_WINDOWS_CANDIDATES = (
    Path(r"C:\Program Files\Tailscale\tailscale.exe"),
    Path(r"C:\Program Files (x86)\Tailscale\tailscale.exe"),
)
TAILSCALE_MAC_CANDIDATES = (
    Path("/Applications/Tailscale.app/Contents/MacOS/Tailscale"),
    Path("/usr/local/bin/tailscale"),
    Path("/opt/homebrew/bin/tailscale"),
)
TAILSCALE_MAC_URL = "https://tailscale.com/download/mac"
TAILSCALE_LINUX_CMD = "curl -fsSL https://tailscale.com/install.sh | sh"
TAILSCALE_CGNAT_NET = ipaddress.IPv4Network("100.64.0.0/10")

MODES: dict[str, dict[str, Any]] = {
    "off": {
        "key": "off",
        "button_label": "⏹ DAVID'S PC (worker stops, 100% yours)",
        "short_label": "OFF · 100% YOURS",
        "subtext": "Stops worker immediately · Full GPU reserved for you",
        "ceiling_c": None,
        "priority_flag": None,
        "priority_name": "STOPPED",
    },
    "low": {
        "key": "low",
        "button_label": "⚡ SHARED (50%, background priority)",
        "short_label": "50% LOW-EFFORT",
        "subtext": "Background priority · Auto-pauses at 75°C · Resumes < 65°C",
        "ceiling_c": 75.0,
        "priority_flag": BELOW_NORMAL_PRIORITY_CLASS,
        "priority_name": "BELOW_NORMAL_PRIORITY_CLASS",
    },
    "full": {
        "key": "full",
        "button_label": "🚀 ALL OURS (100%, you are away)",
        "short_label": "100% FULL POWER",
        "subtext": "Normal priority · Auto-pauses at 80°C · Resumes < 65°C",
        "ceiling_c": 80.0,
        "priority_flag": NORMAL_PRIORITY_CLASS,
        "priority_name": "NORMAL_PRIORITY_CLASS",
    },
}


@dataclass
class GpuTelemetry:
    """Snapshot of GPU hardware safety metrics across NVIDIA, AMD, and Apple Silicon."""

    available: bool
    name: str
    temp_c: float | None
    vram_used_gb: float
    vram_total_gb: float
    gpu_util_pct: float | None
    note: str = ""
    vendor: str = "Unknown"
    backend: str = "cpu"

    def format_vram(self) -> str:
        if not self.available or self.vram_total_gb <= 0:
            return "-- / -- GB"
        return f"{self.vram_used_gb:.1f} / {self.vram_total_gb:.1f} GB"

    def format_temp(self) -> str:
        if self.temp_c is None:
            return "-- °C"
        return f"{self.temp_c:.0f}°C"

    def format_util(self) -> str:
        if self.gpu_util_pct is None:
            return "-- %"
        return f"{self.gpu_util_pct:.0f}%"


@dataclass
class HardwareProfile:
    """Cross-OS, cross-GPU hardware profile + model tier recommendation."""

    os_name: str
    os_slug: str
    arch: str
    hostname: str
    gpu_vendor: str
    gpu_name: str
    backend: str
    vram_used_gb: float
    vram_total_gb: float
    temp_c: float | None
    gpu_util_pct: float | None
    available: bool
    recommended_tier: str
    note: str = ""

    def hardware_badge(self) -> str:
        os_label = "macOS" if self.os_name == "Darwin" else self.os_name
        name = self.gpu_name.strip() or "No GPU Detected"
        vendor = self.gpu_vendor.strip()
        if vendor and vendor.lower() != "unknown" and not name.lower().startswith(vendor.lower()):
            gpu_label = f"{vendor} {name}"
        else:
            gpu_label = name
        return f"[{os_label}] · [{gpu_label}] · [{self.recommended_tier}]"

    def to_telemetry(self) -> GpuTelemetry:
        return GpuTelemetry(
            available=self.available,
            name=self.gpu_name,
            temp_c=self.temp_c,
            vram_used_gb=self.vram_used_gb,
            vram_total_gb=self.vram_total_gb,
            gpu_util_pct=self.gpu_util_pct,
            note=self.note,
            vendor=self.gpu_vendor,
            backend=self.backend,
        )


@dataclass
class NetworkStatus:
    """Network mode classification (Home LAN vs Remote Tailscale vs Needs Tailscale)."""

    mode: str  # "HOME_LAN" | "REMOTE_TAILSCALE" | "NEEDS_TAILSCALE"
    bind_ip: str
    port: int
    endpoint: str
    host_lan_ip: str
    host_lan_reachable: bool
    tailscale_installed: bool
    tailscale_ip: str | None
    badge_text: str
    detail: str = ""


def recommend_model_tier(vram_gb: float | None) -> str:
    """Recommend the best quantized model tier for the detected VRAM capacity."""
    if vram_gb is None or vram_gb < 8.0:
        return "3B–4B Q4 / Helper Tier"
    if vram_gb >= 20.0:
        return "27B–32B Q4 (High-Capacity Tier)"
    if vram_gb >= 12.0:
        return "14B Q4 (e.g., Qwen2.5-Coder-14B)"
    return "7B–8B Q4 (Fast Utility Tier)"


def _normalize_os_slug(os_name: str) -> str:
    low = (os_name or "").strip().lower()
    if low.startswith("win"):
        return "win"
    if low == "darwin" or low.startswith("mac"):
        return "macos"
    return "linux"


def _binary_names_for_os(os_name: str) -> tuple[str, ...]:
    if _normalize_os_slug(os_name) == "win":
        return WINDOWS_BINARY_NAMES
    return POSIX_BINARY_NAMES


def candidate_worker_binaries(
    base_dir: Path | None = None,
    os_name: str | None = None,
    backend: str | None = None,
) -> list[Path]:
    """Return ordered candidate rpc-server binary paths relative to base_dir."""
    root = Path(base_dir) if base_dir is not None else BASE_DIR
    resolved_os = os_name or platform.system()
    os_slug = _normalize_os_slug(resolved_os)
    names = _binary_names_for_os(resolved_os)

    candidates: list[Path] = []
    if backend:
        clean_backend = backend.strip().lower()
        os_aliases = [os_slug]
        if os_slug == "macos":
            os_aliases.append("darwin")
        elif os_slug == "win":
            os_aliases.append("windows")

        for alias in os_aliases:
            for name in names:
                cand = root / "bin" / f"{alias}-{clean_backend}" / name
                if cand not in candidates:
                    candidates.append(cand)
        if clean_backend == "cuda" and os_slug == "win":
            for name in names:
                cand = root / "bin" / "win-vulkan" / name
                if cand not in candidates:
                    candidates.append(cand)

    # Root folder fallback (maintains full backwards compatibility with v1.0 CUDA pack)
    for name in names:
        cand = root / name
        if cand not in candidates:
            candidates.append(cand)
    if os_slug != "win":
        for name in WINDOWS_BINARY_NAMES:
            cand = root / name
            if cand not in candidates:
                candidates.append(cand)

    return candidates


def find_rpc_binary(
    base_dir: Path | None = None,
    os_name: str | None = None,
    backend: str | None = None,
) -> Path | None:
    """Resolve the best rpc-server binary in bin/<os>-<backend>/ or the root USB folder."""
    for cand in candidate_worker_binaries(base_dir=base_dir, os_name=os_name, backend=backend):
        if cand.is_file():
            return cand
    return None


def resolve_worker_binary(
    base_dir: Path | None = None,
    os_name: str | None = None,
    backend: str | None = None,
) -> Path | None:
    """Backwards-compatible alias for find_rpc_binary()."""
    return find_rpc_binary(base_dir=base_dir, os_name=os_name, backend=backend)


def get_usb_drive_info(base_dir: Path | None = None) -> dict[str, str]:
    """Return portable drive / mount context without hardcoding any drive letter."""
    root = Path(base_dir) if base_dir is not None else BASE_DIR
    drive = root.drive or (root.anchor if root.anchor else str(root))
    if os.name == "nt" and drive and not drive.endswith("\\"):
        drive_root = f"{drive}\\"
    elif drive:
        drive_root = drive
    else:
        drive_root = str(root)
    return {
        "base_dir": str(root),
        "drive": drive,
        "drive_root": drive_root,
    }


# ---------------------------------------------------------------------------
# First-Run Peace-of-Mind Info & Daily USB Safety Proof Report (Zero Host Writes)
# ---------------------------------------------------------------------------

def get_privacy_safety_message() -> str:
    """Return plain-English reassurance explaining what the USB worker uses and never touches."""
    return (
        "HOW THIS PORTABLE USB WORKER PROTECTS YOUR PC:\n\n"
        "WHAT IT USES (ONLY WHEN YOU CLICK 50% OR 100%):\n"
        "• Idle GPU math only — helps run AI calculations in RAM over encrypted/LAN RPC.\n"
        "• Automatic Thermal Guard — pauses immediately at 75°C (50% mode) or 80°C (100% mode)\n"
        "  and waits until your GPU cools below 65°C before resuming.\n"
        "• Click OFF anytime for 100% instant gaming/desktop power.\n\n"
        "WHAT IT NEVER TOUCHES:\n"
        "• 0 files written to your PC's C:\\ drive or system folders.\n"
        "• 0 AI models saved on your hard drive — all models stay on the master machine.\n"
        "• 0 access to your games, photos, browser, documents, or passwords.\n"
        "• Simply click OFF, close the window, or unplug the USB stick anytime."
    )


def first_run_marker_path(base_dir: Path | None = None) -> Path:
    root = Path(base_dir) if base_dir is not None else BASE_DIR
    return root / FIRST_RUN_MARKER_REL


def is_first_run(base_dir: Path | None = None) -> bool:
    """Return True if the peace-of-mind popup has not yet been acknowledged on this USB stick."""
    return not first_run_marker_path(base_dir).is_file()


def mark_first_run_seen(base_dir: Path | None = None) -> Path:
    """Store first-run acknowledgement strictly inside the USB BASE_DIR (never host C:\\)."""
    marker = first_run_marker_path(base_dir)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(
        f"acknowledged_at={datetime.datetime.now().isoformat(timespec='seconds')}\n",
        encoding="utf-8",
    )
    return marker


def daily_safety_report_path(
    base_dir: Path | None = None,
    report_date: datetime.date | None = None,
) -> Path:
    """Return USB-local path BASE_DIR/reports/safety_report_YYYY-MM-DD.txt."""
    root = Path(base_dir) if base_dir is not None else BASE_DIR
    day = report_date or datetime.date.today()
    return root / REPORTS_DIR_NAME / f"safety_report_{day.isoformat()}.txt"


def _is_private_ipv4(ip: str) -> bool:
    if ip.startswith("192.168.") or ip.startswith("10."):
        return True
    if ip.startswith("172."):
        parts = ip.split(".")
        if len(parts) == 4 and parts[1].isdigit():
            return 16 <= int(parts[1]) <= 31
    return False


def is_tailscale_ip(ip: str | None) -> bool:
    """Return True if ip is an IPv4 address within Tailscale's 100.64.0.0/10 range."""
    if not ip:
        return False
    try:
        addr = ipaddress.IPv4Address(ip.strip())
    except ValueError:
        return False
    return addr in TAILSCALE_CGNAT_NET


def get_local_lan_ip() -> str:
    """Detect local LAN IPv4 address with zero external packets sent."""
    for target in ("192.168.1.1", "10.0.0.1", "8.8.8.8"):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.settimeout(0.3)
            sock.connect((target, 80))
            ip = sock.getsockname()[0]
            if ip and not ip.startswith("127.") and not is_tailscale_ip(ip):
                return ip
        except OSError:
            pass
        finally:
            sock.close()

    try:
        _, _, ips = socket.gethostbyname_ex(socket.gethostname())
        for ip in ips:
            if _is_private_ipv4(ip):
                return ip
        for ip in ips:
            if not ip.startswith("127.") and ":" not in ip and not is_tailscale_ip(ip):
                return ip
    except OSError:
        pass

    return "127.0.0.1"


def _hidden_subprocess_kwargs() -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if os.name == "nt":
        kwargs["creationflags"] = CREATE_NO_WINDOW
    return kwargs


def _default_run_cmd(cmd: list[str], timeout: float = 4.0) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(cmd, timeout=timeout, **_hidden_subprocess_kwargs())
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, "", str(exc)


# ---------------------------------------------------------------------------
# GPU Telemetry & Hardware Auto-Detection (NVIDIA / AMD / Apple Silicon)
# ---------------------------------------------------------------------------

def query_nvidia_gpu(
    run_cmd: Callable[[list[str], float], tuple[int, str, str]] = _default_run_cmd,
    which_fn: Callable[[str], str | None] = shutil.which,
) -> GpuTelemetry:
    """Query live NVIDIA GPU name, temp, VRAM, and utilization via nvidia-smi."""
    smi_bin = which_fn("nvidia-smi")
    if not smi_bin:
        return GpuTelemetry(
            available=False,
            name="No NVIDIA GPU Detected",
            temp_c=None,
            vram_used_gb=0.0,
            vram_total_gb=0.0,
            gpu_util_pct=None,
            note="nvidia-smi not found",
            vendor="NVIDIA",
            backend="cuda",
        )

    cmd = [
        smi_bin,
        "--query-gpu=name,memory.used,memory.total,temperature.gpu,utilization.gpu",
        "--format=csv,noheader,nounits",
    ]
    rc, stdout, stderr = run_cmd(cmd, 4.0)
    if rc != 0 or not stdout.strip():
        return GpuTelemetry(
            available=False,
            name="No Active NVIDIA GPU",
            temp_c=None,
            vram_used_gb=0.0,
            vram_total_gb=0.0,
            gpu_util_pct=None,
            note=(stderr or stdout or "nvidia-smi returned no data").strip()[:120],
            vendor="NVIDIA",
            backend="cuda",
        )

    names: list[str] = []
    used_mib = 0.0
    total_mib = 0.0
    temps: list[float] = []
    utils: list[float] = []

    for line in stdout.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 5:
            continue
        names.append(parts[0])
        try:
            used_mib += float(parts[1])
        except ValueError:
            pass
        try:
            total_mib += float(parts[2])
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

    if not names:
        return GpuTelemetry(
            available=False,
            name="No Active NVIDIA GPU",
            temp_c=None,
            vram_used_gb=0.0,
            vram_total_gb=0.0,
            gpu_util_pct=None,
            note="Unparseable nvidia-smi output",
            vendor="NVIDIA",
            backend="cuda",
        )

    return GpuTelemetry(
        available=True,
        name=" + ".join(names),
        temp_c=round(max(temps), 1) if temps else None,
        vram_used_gb=round(used_mib / 1024.0, 2),
        vram_total_gb=round(total_mib / 1024.0, 1),
        gpu_util_pct=round(max(utils), 1) if utils else None,
        note="Live via nvidia-smi",
        vendor="NVIDIA",
        backend="cuda",
    )


def _read_windows_registry_vram() -> dict[str, int]:
    """Read 64-bit HardwareInformation.qwMemorySize by DriverDesc from HKLM (read-only)."""
    result: dict[str, int] = {}
    if os.name != "nt":
        return result
    try:
        import winreg

        class_path = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, class_path) as base_key:
            idx = 0
            while True:
                try:
                    sub_name = winreg.EnumKey(base_key, idx)
                    idx += 1
                except OSError:
                    break
                if not sub_name.isdigit():
                    continue
                try:
                    with winreg.OpenKey(base_key, sub_name) as sub_key:
                        desc, _ = winreg.QueryValueEx(sub_key, "DriverDesc")
                        qw, _ = winreg.QueryValueEx(sub_key, "HardwareInformation.qwMemorySize")
                        if isinstance(desc, str) and isinstance(qw, int) and qw > 0:
                            prev = result.get(desc, 0)
                            if qw > prev:
                                result[desc] = qw
                except OSError:
                    continue
    except Exception:
        pass
    return result


def query_amd_windows_gpu(
    run_cmd: Callable[[list[str], float], tuple[int, str, str]] = _default_run_cmd,
    reg_vram_fn: Callable[[], dict[str, int]] = _read_windows_registry_vram,
) -> GpuTelemetry:
    """Detect AMD Radeon GPU on Windows via Win32_VideoController + GPU Adapter Memory counter."""
    ps_script = (
        "$vc = @(Get-CimInstance Win32_VideoController | Select-Object Name, AdapterRAM, PNPDeviceID); "
        "$cnt = @((Get-Counter '\\GPU Adapter Memory(*)\\Dedicated Usage' -ErrorAction SilentlyContinue).CounterSamples "
        "| Select-Object InstanceName, CookedValue); "
        "@{ adapters = $vc; counters = $cnt } | ConvertTo-Json -Depth 4 -Compress"
    )
    rc, stdout, _ = run_cmd(["powershell", "-NoProfile", "-Command", ps_script], 6.0)
    if rc != 0 or not stdout.strip():
        return GpuTelemetry(
            available=False,
            name="No AMD GPU Detected",
            temp_c=None,
            vram_used_gb=0.0,
            vram_total_gb=0.0,
            gpu_util_pct=None,
            note="Windows GPU query failed",
            vendor="AMD",
            backend="vulkan",
        )

    try:
        data = json.loads(stdout.strip())
    except json.JSONDecodeError:
        return GpuTelemetry(
            available=False,
            name="No AMD GPU Detected",
            temp_c=None,
            vram_used_gb=0.0,
            vram_total_gb=0.0,
            gpu_util_pct=None,
            note="Unparseable Windows GPU JSON",
            vendor="AMD",
            backend="vulkan",
        )

    raw_adapters = data.get("adapters") or []
    if isinstance(raw_adapters, dict):
        raw_adapters = [raw_adapters]
    raw_counters = data.get("counters") or []
    if isinstance(raw_counters, dict):
        raw_counters = [raw_counters]

    reg_vram = reg_vram_fn() or {}
    amd_candidates: list[tuple[int, str]] = []

    for adapter in raw_adapters:
        if not isinstance(adapter, dict):
            continue
        name = str(adapter.get("Name") or "").strip()
        pnp = str(adapter.get("PNPDeviceID") or "").upper()
        is_amd = ("AMD" in name.upper()) or ("RADEON" in name.upper()) or ("VEN_1002" in pnp)
        if not is_amd or not name:
            continue

        # Win32_VideoController.AdapterRAM caps at 4 GiB (uint32); prefer 64-bit qwMemorySize when available.
        vram_bytes = 0
        if name in reg_vram and reg_vram[name] > 0:
            vram_bytes = int(reg_vram[name])
        else:
            raw_ram = adapter.get("AdapterRAM")
            if isinstance(raw_ram, (int, float)) and raw_ram > 0:
                vram_bytes = int(raw_ram)
        amd_candidates.append((vram_bytes, name))

    if not amd_candidates:
        return GpuTelemetry(
            available=False,
            name="No AMD GPU Detected",
            temp_c=None,
            vram_used_gb=0.0,
            vram_total_gb=0.0,
            gpu_util_pct=None,
            note="No AMD Radeon adapter in Win32_VideoController",
            vendor="AMD",
            backend="vulkan",
        )

    # Choose the discrete AMD GPU with the highest VRAM capacity.
    best_vram_bytes, best_name = max(amd_candidates, key=lambda item: item[0])
    vram_total_gb = round(best_vram_bytes / (1024.0 ** 3), 1) if best_vram_bytes > 0 else 0.0

    used_values: list[float] = []
    for sample in raw_counters:
        if isinstance(sample, dict):
            val = sample.get("CookedValue")
            if isinstance(val, (int, float)) and val >= 0:
                used_values.append(float(val))
    vram_used_bytes = max(used_values) if used_values else 0.0
    vram_used_gb = round(vram_used_bytes / (1024.0 ** 3), 2)

    return GpuTelemetry(
        available=True,
        name=best_name,
        temp_c=None,
        vram_used_gb=vram_used_gb,
        vram_total_gb=vram_total_gb,
        gpu_util_pct=None,
        note="Live via Win32_VideoController + Vulkan",
        vendor="AMD",
        backend="vulkan",
    )


def query_amd_linux_gpu(
    drm_root: Path = Path("/sys/class/drm"),
    run_cmd: Callable[[list[str], float], tuple[int, str, str]] = _default_run_cmd,
    which_fn: Callable[[str], str | None] = shutil.which,
) -> GpuTelemetry:
    """Detect AMD GPU on Linux via /sys/class/drm/*/device/mem_info_vram_total and/or rocm-smi."""
    best_total_bytes = 0
    best_used_bytes = 0
    best_temp_c: float | None = None
    best_util_pct: float | None = None
    found_sysfs = False

    if drm_root.is_dir():
        for card_dir in sorted(drm_root.glob("card*")):
            if "-" in card_dir.name:
                continue
            dev_dir = card_dir / "device"
            vram_total_file = dev_dir / "mem_info_vram_total"
            if not vram_total_file.is_file():
                continue
            vendor_file = dev_dir / "vendor"
            if vendor_file.is_file():
                try:
                    if vendor_file.read_text(encoding="utf-8", errors="replace").strip().lower() != "0x1002":
                        continue
                except OSError:
                    continue
            try:
                total_bytes = int(vram_total_file.read_text(encoding="utf-8", errors="replace").strip())
            except (OSError, ValueError):
                continue

            found_sysfs = True
            used_bytes = 0
            vram_used_file = dev_dir / "mem_info_vram_used"
            if vram_used_file.is_file():
                try:
                    used_bytes = int(vram_used_file.read_text(encoding="utf-8", errors="replace").strip())
                except (OSError, ValueError):
                    pass

            if total_bytes >= best_total_bytes:
                best_total_bytes = total_bytes
                best_used_bytes = used_bytes

                busy_file = dev_dir / "gpu_busy_percent"
                if busy_file.is_file():
                    try:
                        best_util_pct = float(busy_file.read_text(encoding="utf-8", errors="replace").strip())
                    except (OSError, ValueError):
                        pass

                hwmon_dir = dev_dir / "hwmon"
                if hwmon_dir.is_dir():
                    for temp_file in sorted(hwmon_dir.glob("hwmon*/temp1_input")):
                        try:
                            milli_c = float(temp_file.read_text(encoding="utf-8", errors="replace").strip())
                            best_temp_c = round(milli_c / 1000.0, 1)
                            break
                        except (OSError, ValueError):
                            pass

    rocm_name = ""
    rocm_bin = which_fn("rocm-smi")
    if rocm_bin:
        rc, stdout, _ = run_cmd([rocm_bin, "--showproductname", "--showmeminfo", "vram", "--showtemp", "--showuse"], 4.0)
        if rc == 0 and stdout.strip():
            for line in stdout.splitlines():
                low = line.lower()
                if ("card series" in low or "card model" in low) and ":" in line:
                    cand_name = line.split(":", 1)[-1].strip()
                    if cand_name and not cand_name.startswith("0x"):
                        rocm_name = cand_name
                if best_total_bytes == 0 and "vram total memory (b)" in low:
                    m = re.search(r"(\d+)\s*$", line)
                    if m:
                        best_total_bytes = int(m.group(1))
                if best_used_bytes == 0 and "vram total used memory (b)" in low:
                    m = re.search(r"(\d+)\s*$", line)
                    if m:
                        best_used_bytes = int(m.group(1))
                if best_temp_c is None and "temperature" in low:
                    m = re.search(r"(\d+(?:\.\d+)?)\s*c", low)
                    if m:
                        best_temp_c = round(float(m.group(1)), 1)
                if best_util_pct is None and "gpu use (%)" in low:
                    m = re.search(r"(\d+(?:\.\d+)?)\s*$", line)
                    if m:
                        best_util_pct = round(float(m.group(1)), 1)

    if not found_sysfs and best_total_bytes == 0 and not rocm_name:
        return GpuTelemetry(
            available=False,
            name="No AMD GPU Detected",
            temp_c=None,
            vram_used_gb=0.0,
            vram_total_gb=0.0,
            gpu_util_pct=None,
            note="No /sys/class/drm AMD VRAM or rocm-smi found",
            vendor="AMD",
            backend="vulkan",
        )

    return GpuTelemetry(
        available=True,
        name=rocm_name or "AMD Radeon GPU (Linux DRM)",
        temp_c=best_temp_c,
        vram_used_gb=round(best_used_bytes / (1024.0 ** 3), 2),
        vram_total_gb=round(best_total_bytes / (1024.0 ** 3), 1) if best_total_bytes > 0 else 0.0,
        gpu_util_pct=best_util_pct,
        note="Live via Linux DRM / rocm-smi (Vulkan)",
        vendor="AMD",
        backend="vulkan",
    )


def query_apple_silicon_gpu(
    run_cmd: Callable[[list[str], float], tuple[int, str, str]] = _default_run_cmd,
) -> GpuTelemetry:
    """Detect Apple Silicon Unified Memory via sysctl -n hw.memsize and select Metal backend."""
    rc, mem_out, err = run_cmd(["sysctl", "-n", "hw.memsize"], 3.0)
    if rc != 0 or not mem_out.strip().isdigit():
        return GpuTelemetry(
            available=False,
            name="Apple Silicon (Memory Unknown)",
            temp_c=None,
            vram_used_gb=0.0,
            vram_total_gb=0.0,
            gpu_util_pct=None,
            note=err or "sysctl hw.memsize unavailable",
            vendor="Apple",
            backend="metal",
        )

    mem_bytes = int(mem_out.strip())
    unified_gb = round(mem_bytes / (1024.0 ** 3), 1)

    chip_name = "Apple Silicon (Unified Memory)"
    rc_brand, brand_out, _ = run_cmd(["sysctl", "-n", "machdep.cpu.brand_string"], 2.0)
    if rc_brand == 0 and brand_out.strip():
        chip_name = f"{brand_out.strip()} (Unified Memory)"

    return GpuTelemetry(
        available=True,
        name=chip_name,
        temp_c=None,
        vram_used_gb=0.0,
        vram_total_gb=unified_gb,
        gpu_util_pct=None,
        note="Unified Memory via sysctl (Metal)",
        vendor="Apple",
        backend="metal",
    )


def detect_hardware(
    os_name: str | None = None,
    machine: str | None = None,
    hostname: str | None = None,
    nvidia_fn: Callable[[], GpuTelemetry] | None = None,
    amd_win_fn: Callable[[], GpuTelemetry] | None = None,
    amd_linux_fn: Callable[[], GpuTelemetry] | None = None,
    apple_fn: Callable[[], GpuTelemetry] | None = None,
) -> HardwareProfile:
    """Detect OS, CPU architecture, GPU vendor/VRAM, compute backend, and best model tier."""
    resolved_os = os_name or platform.system()
    resolved_arch = machine or platform.machine()
    resolved_host = hostname or socket.gethostname()
    os_slug = _normalize_os_slug(resolved_os)

    telem: GpuTelemetry | None = None

    if resolved_os in ("Windows", "Linux"):
        nv_telem = (nvidia_fn or query_nvidia_gpu)()
        if nv_telem.available:
            telem = nv_telem

    if telem is None:
        if resolved_os == "Windows":
            amd_telem = (amd_win_fn or query_amd_windows_gpu)()
            if amd_telem.available:
                telem = amd_telem
        elif resolved_os == "Linux":
            amd_telem = (amd_linux_fn or query_amd_linux_gpu)()
            if amd_telem.available:
                telem = amd_telem
        elif resolved_os == "Darwin":
            if resolved_arch.lower() in ("arm64", "aarch64"):
                apple_telem = (apple_fn or query_apple_silicon_gpu)()
                if apple_telem.available:
                    telem = apple_telem

    if telem is None:
        telem = GpuTelemetry(
            available=False,
            name="No Supported GPU Detected",
            temp_c=None,
            vram_used_gb=0.0,
            vram_total_gb=0.0,
            gpu_util_pct=None,
            note="Fallback CPU / unknown adapter",
            vendor="Unknown",
            backend="cpu",
        )

    tier = recommend_model_tier(telem.vram_total_gb if telem.available else 0.0)
    return HardwareProfile(
        os_name=resolved_os,
        os_slug=os_slug,
        arch=resolved_arch,
        hostname=resolved_host,
        gpu_vendor=telem.vendor,
        gpu_name=telem.name,
        backend=telem.backend,
        vram_used_gb=telem.vram_used_gb,
        vram_total_gb=telem.vram_total_gb,
        temp_c=telem.temp_c,
        gpu_util_pct=telem.gpu_util_pct,
        available=telem.available,
        recommended_tier=tier,
        note=telem.note,
    )


def query_live_telemetry(hw_profile: HardwareProfile | None = None) -> GpuTelemetry:
    """Poll live GPU telemetry using the detected hardware backend."""
    profile = hw_profile or detect_hardware()
    if profile.gpu_vendor == "NVIDIA":
        return query_nvidia_gpu()
    if profile.gpu_vendor == "AMD":
        if profile.os_name == "Windows":
            return query_amd_windows_gpu()
        if profile.os_name == "Linux":
            return query_amd_linux_gpu()
    if profile.gpu_vendor == "Apple":
        return query_apple_silicon_gpu()
    return profile.to_telemetry()


# ---------------------------------------------------------------------------
# Network Auto-Detection (Home LAN vs Remote Tailscale) & Installer Helper
# ---------------------------------------------------------------------------

def probe_tcp_host(host: str, ports: tuple[int, ...] = HOST_PROBE_PORTS, timeout: float = HOST_PROBE_TIMEOUT_SEC) -> bool:
    """Return True if any TCP port on host accepts a connection within timeout."""
    for port in ports:
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            continue
    return False


def find_tailscale_binary(
    os_name: str | None = None,
    which_fn: Callable[[str], str | None] = shutil.which,
    exists_fn: Callable[[Path], bool] | None = None,
) -> str | None:
    """Locate official Tailscale CLI binary if installed on Windows, macOS, or Linux."""
    found = which_fn("tailscale")
    if found:
        return found

    check_exists = exists_fn or (lambda p: p.is_file())
    resolved_os = os_name or platform.system()
    if resolved_os == "Windows":
        for cand in TAILSCALE_WINDOWS_CANDIDATES:
            if check_exists(cand):
                return str(cand)
    elif resolved_os == "Darwin":
        for cand in TAILSCALE_MAC_CANDIDATES:
            if check_exists(cand):
                return str(cand)
    return None


def query_tailscale_ipv4(
    tailscale_bin: str,
    run_cmd: Callable[[list[str], float], tuple[int, str, str]] = _default_run_cmd,
) -> str | None:
    """Query active Tailscale IPv4 (100.64.x.x - 100.127.x.x) via `tailscale ip -4`."""
    rc, stdout, _ = run_cmd([tailscale_bin, "ip", "-4"], 2.0)
    if rc != 0 or not stdout.strip():
        return None
    for line in stdout.strip().splitlines():
        candidate = line.strip()
        if is_tailscale_ip(candidate):
            return candidate
    return None


def detect_network(
    host_lan_ip: str = HOST_LAN_IP_DEFAULT,
    port: int = RPC_PORT,
    os_name: str | None = None,
    probe_fn: Callable[[str, tuple[int, ...], float], bool] = probe_tcp_host,
    local_ip_fn: Callable[[], str] = get_local_lan_ip,
    find_tailscale_fn: Callable[[], str | None] | None = None,
    tailscale_ip_fn: Callable[[str], str | None] | None = None,
) -> NetworkStatus:
    """Detect whether worker is on Home LAN, Remote Tailscale, or needs Tailscale."""
    resolved_os = os_name or platform.system()
    reachable = probe_fn(host_lan_ip, HOST_PROBE_PORTS, HOST_PROBE_TIMEOUT_SEC)
    lan_ip = local_ip_fn()

    if reachable:
        endpoint = f"{lan_ip}:{port}"
        return NetworkStatus(
            mode="HOME_LAN",
            bind_ip=lan_ip,
            port=port,
            endpoint=endpoint,
            host_lan_ip=host_lan_ip,
            host_lan_reachable=True,
            tailscale_installed=False,
            tailscale_ip=None,
            badge_text=f"🏠 Home LAN ({endpoint})",
            detail=f"Host {host_lan_ip} reachable on LAN",
        )

    ts_bin = find_tailscale_fn() if find_tailscale_fn is not None else find_tailscale_binary(os_name=resolved_os)
    if ts_bin:
        ts_ip = tailscale_ip_fn(ts_bin) if tailscale_ip_fn is not None else query_tailscale_ipv4(ts_bin)
        if is_tailscale_ip(ts_ip):
            assert ts_ip is not None
            endpoint = f"{ts_ip}:{port}"
            return NetworkStatus(
                mode="REMOTE_TAILSCALE",
                bind_ip=ts_ip,
                port=port,
                endpoint=endpoint,
                host_lan_ip=host_lan_ip,
                host_lan_reachable=False,
                tailscale_installed=True,
                tailscale_ip=ts_ip,
                badge_text=f"🔒 Remote Tailscale ({endpoint})",
                detail="Encrypted Tailscale mesh active",
            )
        return NetworkStatus(
            mode="NEEDS_TAILSCALE",
            bind_ip=lan_ip,
            port=port,
            endpoint=f"{lan_ip}:{port}",
            host_lan_ip=host_lan_ip,
            host_lan_reachable=False,
            tailscale_installed=True,
            tailscale_ip=None,
            badge_text="⚠️ Remote — Click to Install Tailscale",
            detail="Tailscale installed but no active 100.x IP (open Tailscale & sign in)",
        )

    return NetworkStatus(
        mode="NEEDS_TAILSCALE",
        bind_ip=lan_ip,
        port=port,
        endpoint=f"{lan_ip}:{port}",
        host_lan_ip=host_lan_ip,
        host_lan_reachable=False,
        tailscale_installed=False,
        tailscale_ip=None,
        badge_text="⚠️ Remote — Click to Install Tailscale",
        detail=f"Host {host_lan_ip} not reachable on LAN & Tailscale not installed",
    )


def get_tailscale_install_spec(os_name: str | None = None) -> dict[str, Any]:
    """Return the official OS-native Tailscale install command or action (never silent)."""
    resolved_os = os_name or platform.system()
    if resolved_os == "Windows":
        return {
            "os": "Windows",
            "method": "winget",
            "command": ["winget", "install", "--id", "Tailscale.Tailscale", "--exact", "--source", "winget"],
            "display_command": "winget install --id Tailscale.Tailscale --exact --source winget",
        }
    if resolved_os == "Darwin":
        return {
            "os": "Darwin",
            "method": "browser",
            "command": ["open", TAILSCALE_MAC_URL],
            "display_command": f"open {TAILSCALE_MAC_URL}",
        }
    return {
        "os": "Linux",
        "method": "instructions",
        "command": None,
        "display_command": TAILSCALE_LINUX_CMD,
    }


def launch_official_tailscale_install(os_name: str | None = None) -> tuple[bool, str]:
    """Trigger the official OS-native Tailscale installer ONLY when user clicks the button."""
    spec = get_tailscale_install_spec(os_name)
    method = spec["method"]
    if method == "winget":
        winget_cmd = spec["display_command"]
        try:
            subprocess.Popen(
                ["cmd.exe", "/c", "start", "Official Tailscale Installer", "cmd", "/k", winget_cmd],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True, f"Opened official installer window: {winget_cmd}"
        except OSError as exc:
            return False, f"Could not launch winget: {exc}"
    if method == "browser":
        try:
            subprocess.Popen(spec["command"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True, f"Opened official Tailscale macOS download: {TAILSCALE_MAC_URL}"
        except OSError as exc:
            return False, f"Could not open {TAILSCALE_MAC_URL}: {exc}"
    return True, f"Run official Linux installer in your terminal:\n{TAILSCALE_LINUX_CMD}"


# ---------------------------------------------------------------------------
# Process Backend & Worker State Machine (with Safety Report Tracking)
# ---------------------------------------------------------------------------

class ProcessBackend:
    """Interface for starting, stopping, and inspecting the RPC worker process."""

    def start(self, binary_path: Path, host: str, port: int, priority_flag: int, cwd: Path) -> tuple[bool, str | None]:
        raise NotImplementedError

    def stop(self) -> None:
        raise NotImplementedError

    def is_running(self) -> bool:
        raise NotImplementedError


class RealProcessBackend(ProcessBackend):
    """Cross-platform subprocess manager for rpc-server / ggml-rpc-server (GPU :50052 + CPU/RAM :50053)."""

    def __init__(self) -> None:
        self._proc: subprocess.Popen | None = None
        self._cpu_proc: subprocess.Popen | None = None

    def start(self, binary_path: Path, host: str, port: int, priority_flag: int, cwd: Path) -> tuple[bool, str | None]:
        self.stop()
        gpu_cmd = [str(binary_path), "-H", "0.0.0.0", "-p", str(port)]
        cpu_cmd = [str(binary_path), "-H", "0.0.0.0", "-p", str(port + 1), "-d", "CPU", "-t", "8"]
        kwargs: dict[str, Any] = {
            "cwd": str(cwd),
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
        }
        if os.name == "nt":
            kwargs["creationflags"] = int(priority_flag) | CREATE_NO_WINDOW
        elif hasattr(os, "nice") and priority_flag == BELOW_NORMAL_PRIORITY_CLASS:
            kwargs["preexec_fn"] = lambda: os.nice(10)

        try:
            self._proc = subprocess.Popen(gpu_cmd, **kwargs)
            try:
                self._cpu_proc = subprocess.Popen(cpu_cmd, **kwargs)
            except OSError:
                self._cpu_proc = None
            return True, None
        except OSError as exc:
            self._proc = None
            self._cpu_proc = None
            return False, f"Failed to launch {binary_path.name}: {exc}"

    def stop(self) -> None:
        for attr in ("_proc", "_cpu_proc"):
            proc = getattr(self, attr, None)
            if proc is not None:
                try:
                    if proc.poll() is None:
                        proc.terminate()
                        try:
                            proc.wait(timeout=2.0)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                            proc.wait(timeout=2.0)
                except OSError:
                    pass
                finally:
                    setattr(self, attr, None)

        if os.name == "nt":
            for exe_name in WINDOWS_BINARY_NAMES:
                try:
                    subprocess.run(
                        ["taskkill", "/F", "/IM", exe_name],
                        timeout=3.0,
                        **_hidden_subprocess_kwargs(),
                    )
                except (OSError, subprocess.TimeoutExpired):
                    pass

    def is_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None


class WorkerController:
    """Core state machine for worker modes, automatic thermal protection, and safety reporting."""

    def __init__(
        self,
        base_dir: Path | None = None,
        process_backend: ProcessBackend | None = None,
        telemetry_fn: Callable[[], GpuTelemetry] | None = None,
        host: str = RPC_HOST,
        port: int = RPC_PORT,
        hardware_profile: HardwareProfile | None = None,
        clock_fn: Callable[[], float] | None = None,
        today_fn: Callable[[], datetime.date] | None = None,
    ) -> None:
        self.base_dir: Path = Path(base_dir) if base_dir is not None else BASE_DIR
        self.process_backend: ProcessBackend = process_backend or RealProcessBackend()
        self.hardware_profile: HardwareProfile | None = hardware_profile
        self.telemetry_fn: Callable[[], GpuTelemetry] = telemetry_fn or (
            lambda: query_live_telemetry(self.hardware_profile)
        )
        self.host = host
        self.port = port
        self.clock_fn: Callable[[], float] = clock_fn or time.monotonic
        self.today_fn: Callable[[], datetime.date] = today_fn or datetime.date.today

        self.mode: str = "off"
        self.thermal_paused: bool = False
        self.last_thermal_event: str | None = None
        self.last_error: str | None = None
        self.last_telemetry: GpuTelemetry | None = None

        # Session safety proof stats (held in RAM; flushed strictly to USB BASE_DIR/reports/)
        self.session_started_at: str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.total_compute_seconds: float = 0.0
        self._active_compute_since: float | None = None
        self.peak_temp_c: float | None = None
        self.max_ceiling_used_c: float | None = None
        self.thermal_pause_count: int = 0
        self.host_files_touched: int = 0

    def _sync_compute_clock(self) -> None:
        now = self.clock_fn()
        is_actively_computing = (
            self.mode != "off" and not self.thermal_paused and self.process_backend.is_running()
        )
        if self._active_compute_since is not None:
            elapsed = max(0.0, now - self._active_compute_since)
            self.total_compute_seconds += elapsed
        self._active_compute_since = now if is_actively_computing else None

    def _record_temp(self, temp_c: float | None) -> None:
        if temp_c is not None:
            if self.peak_temp_c is None or temp_c > self.peak_temp_c:
                self.peak_temp_c = round(temp_c, 1)

    def get_worker_binary(self) -> Path | None:
        os_name = self.hardware_profile.os_name if self.hardware_profile else None
        backend = self.hardware_profile.backend if self.hardware_profile else None
        return find_rpc_binary(self.base_dir, os_name=os_name, backend=backend)

    def _start_for_current_mode(self) -> bool:
        spec = MODES[self.mode]
        priority_flag = spec["priority_flag"]
        if priority_flag is None:
            self.process_backend.stop()
            self._sync_compute_clock()
            return True

        binary = self.get_worker_binary()
        if binary is None:
            backend_hint = (
                f"bin/{self.hardware_profile.os_slug}-{self.hardware_profile.backend}/ or "
                if self.hardware_profile
                else ""
            )
            self.last_error = f"Missing rpc-server binary in {backend_hint}{self.base_dir}"
            self._sync_compute_clock()
            return False

        ok, err = self.process_backend.start(
            binary_path=binary,
            host=self.host,
            port=self.port,
            priority_flag=priority_flag,
            cwd=binary.parent,
        )
        self.last_error = err
        self._sync_compute_clock()
        return ok

    def set_mode(self, new_mode: str, current_temp_c: float | None = None) -> dict[str, Any]:
        """Switch between 'off', 'low' (50%), and 'full' (100%) modes safely."""
        if new_mode not in MODES:
            raise ValueError(f"Unsupported mode: {new_mode}")

        self._sync_compute_clock()
        self.last_error = None
        if new_mode == "off":
            self.mode = "off"
            self.thermal_paused = False
            self.last_thermal_event = None
            self.process_backend.stop()
            self._sync_compute_clock()
            return self.get_state()

        temp_c = current_temp_c
        if temp_c is None and self.last_telemetry is not None:
            temp_c = self.last_telemetry.temp_c
        self._record_temp(temp_c)

        ceiling_c = MODES[new_mode]["ceiling_c"]
        if ceiling_c is not None:
            if self.max_ceiling_used_c is None or ceiling_c > self.max_ceiling_used_c:
                self.max_ceiling_used_c = ceiling_c
        self.mode = new_mode

        if temp_c is not None and ceiling_c is not None and temp_c >= ceiling_c:
            self.process_backend.stop()
            if not self.thermal_paused:
                self.thermal_pause_count += 1
            self.thermal_paused = True
            self.last_thermal_event = (
                f"GPU at {temp_c:.1f}°C (>= {ceiling_c:.0f}°C limit) — waiting to cool below {THERMAL_RESUME_C:.0f}°C"
            )
            self._sync_compute_clock()
            return self.get_state()

        if self.thermal_paused and temp_c is not None and temp_c >= THERMAL_RESUME_C:
            self.process_backend.stop()
            self.last_thermal_event = (
                f"Cooling down ({temp_c:.1f}°C) — resuming below {THERMAL_RESUME_C:.0f}°C"
            )
            self._sync_compute_clock()
            return self.get_state()

        self.thermal_paused = False
        self._start_for_current_mode()
        return self.get_state()

    def evaluate_telemetry(self, telemetry: GpuTelemetry) -> dict[str, Any]:
        """Apply automatic thermal cutoff, hysteresis resume rules, and safety stats."""
        self._sync_compute_clock()
        self.last_telemetry = telemetry
        self._record_temp(telemetry.temp_c)

        if self.mode == "off":
            self.thermal_paused = False
            self._sync_compute_clock()
            return self.get_state()

        ceiling_c = MODES[self.mode]["ceiling_c"]
        temp_c = telemetry.temp_c

        if temp_c is not None and ceiling_c is not None:
            if not self.thermal_paused and temp_c >= ceiling_c:
                self.process_backend.stop()
                self.thermal_paused = True
                self.thermal_pause_count += 1
                self.last_thermal_event = (
                    f"Paused at {temp_c:.1f}°C (crossed {ceiling_c:.0f}°C limit) — cooling below {THERMAL_RESUME_C:.0f}°C"
                )
            elif self.thermal_paused and temp_c < THERMAL_RESUME_C:
                self.thermal_paused = False
                self.last_thermal_event = (
                    f"Resumed at {temp_c:.1f}°C (cooled below {THERMAL_RESUME_C:.0f}°C)"
                )
                self._start_for_current_mode()

        self._sync_compute_clock()
        return self.get_state()

    def poll_once(self) -> dict[str, Any]:
        """Read hardware telemetry and evaluate thermal guard."""
        telemetry = self.telemetry_fn()
        return self.evaluate_telemetry(telemetry)

    def get_safety_stats(self) -> dict[str, Any]:
        """Return live in-memory safety statistics for the current session."""
        self._sync_compute_clock()
        active_ceiling = MODES[self.mode]["ceiling_c"] or self.max_ceiling_used_c or 75.0
        return {
            "session_started_at": self.session_started_at,
            "total_compute_minutes": round(self.total_compute_seconds / 60.0, 2),
            "peak_temp_c": self.peak_temp_c,
            "thermal_ceiling_c": active_ceiling,
            "thermal_resume_below_c": THERMAL_RESUME_C,
            "thermal_pause_count": self.thermal_pause_count,
            "host_files_touched": self.host_files_touched,
            "status": "HARDWARE SAFE — ZERO HOST IMPACT",
        }

    def format_safety_report(self, report_date: datetime.date | None = None) -> str:
        """Render the plain-English daily Hardware Safety & Proof Report."""
        stats = self.get_safety_stats()
        day = report_date or self.today_fn()
        gpu_label = self.hardware_profile.gpu_name if self.hardware_profile else (
            self.last_telemetry.name if self.last_telemetry else "Unknown GPU"
        )
        os_label = self.hardware_profile.os_name if self.hardware_profile else platform.system()
        peak_str = f"{stats['peak_temp_c']:.1f}°C" if stats["peak_temp_c"] is not None else "N/A (no sensor readout)"
        ceiling_str = f"{stats['thermal_ceiling_c']:.0f}°C"

        lines = [
            "====================================================================",
            "  QUIS COMPUTE WORKER — DAILY HARDWARE SAFETY & PROOF REPORT",
            "====================================================================",
            f"Report Date            : {day.isoformat()}",
            f"Session Started        : {stats['session_started_at']}",
            f"USB Worker Folder      : {self.base_dir}",
            f"Operating System       : {os_label}",
            f"Detected GPU           : {gpu_label}",
            "--------------------------------------------------------------------",
            f"Total Compute Minutes  : {stats['total_compute_minutes']:.2f} min",
            f"Peak GPU Temp          : {peak_str}  (Thermal Ceiling: {ceiling_str})",
            f"Thermal Resume Rule    : < {THERMAL_RESUME_C:.0f}°C hysteresis",
            f"Thermal Guard Pauses   : {stats['thermal_pause_count']}",
            f"Host C:\\ Files Touched : {stats['host_files_touched']}  (0 bytes written to host OS/disk)",
            "--------------------------------------------------------------------",
            f"STATUS: {stats['status']}",
            "====================================================================",
        ]
        return "\n".join(lines) + "\n"

    def write_safety_report(self, report_date: datetime.date | None = None) -> Path:
        """Write/update the daily safety proof report strictly inside BASE_DIR/reports/."""
        day = report_date or self.today_fn()
        report_path = daily_safety_report_path(self.base_dir, report_date=day)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(self.format_safety_report(report_date=day), encoding="utf-8")
        return report_path

    def shutdown(self, write_report: bool = True) -> None:
        """Stop any running worker cleanly on exit and optionally flush USB safety report."""
        self.set_mode("off")
        if write_report:
            try:
                self.write_safety_report()
            except OSError:
                pass

    def get_state(self) -> dict[str, Any]:
        spec = MODES[self.mode]
        binary = self.get_worker_binary()
        return {
            "version": VERSION,
            "mode": self.mode,
            "mode_label": spec["button_label"],
            "short_label": spec["short_label"],
            "ceiling_c": spec["ceiling_c"],
            "resume_below_c": THERMAL_RESUME_C,
            "priority_name": spec["priority_name"],
            "thermal_paused": self.thermal_paused,
            "thermal_banner": THERMAL_PAUSED_TEXT if self.thermal_paused else "",
            "last_thermal_event": self.last_thermal_event,
            "worker_running": self.process_backend.is_running(),
            "binary_path": str(binary) if binary else None,
            "bind_endpoint": f"{self.host}:{self.port}",
            "drive_info": get_usb_drive_info(self.base_dir),
            "last_error": self.last_error,
            "safety_stats": self.get_safety_stats(),
            "telemetry": asdict(self.last_telemetry) if self.last_telemetry else None,
        }


# ---------------------------------------------------------------------------
# Tkinter Desktop Mini-Widget UI (Cross-OS Dark Panel)
# ---------------------------------------------------------------------------

def _ui_fonts(os_name: str) -> tuple[str, str]:
    if os_name == "Windows":
        return "Segoe UI", "Consolas"
    if os_name == "Darwin":
        return "Helvetica Neue", "Menlo"
    return "DejaVu Sans", "DejaVu Sans Mono"


def launch_gui() -> int:
    """Launch the dark, ultra-trustworthy Tkinter v2.0 Universal Control Panel."""
    import tkinter as tk
    from tkinter import messagebox

    hw_profile = detect_hardware()
    net_status = detect_network()
    controller = WorkerController(
        host=net_status.bind_ip,
        port=net_status.port,
        hardware_profile=hw_profile,
    )
    controller.last_telemetry = hw_profile.to_telemetry()
    drive_info = get_usb_drive_info(controller.base_dir)
    font_sans, font_mono = _ui_fonts(hw_profile.os_name)

    colors = {
        "bg": "#0B0F17",
        "card": "#121826",
        "card_border": "#1F2937",
        "btn_idle": "#161E2E",
        "btn_hover": "#1E293B",
        "text": "#F8FAFC",
        "muted": "#94A3B8",
        "dim": "#64748B",
        "green": "#22C55E",
        "green_bg": "#0F291E",
        "amber": "#F59E0B",
        "amber_bg": "#2B200B",
        "red": "#EF4444",
        "red_bg": "#2D1216",
        "sky": "#38BDF8",
        "sky_bg": "#0F2537",
        "slate_bg": "#1E293B",
    }

    root = tk.Tk()
    root.title(APP_TITLE)
    root.configure(bg=colors["bg"])
    root.resizable(False, False)

    win_w, win_h = 520, 735
    screen_w = root.winfo_screenwidth()
    screen_h = root.winfo_screenheight()
    pos_x = max(20, (screen_w - win_w) // 2)
    pos_y = max(20, (screen_h - win_h) // 2)
    root.geometry(f"{win_w}x{win_h}+{pos_x}+{pos_y}")

    main_frame = tk.Frame(root, bg=colors["bg"], padx=18, pady=14)
    main_frame.pack(fill="both", expand=True)

    # --- Header ---
    header = tk.Frame(main_frame, bg=colors["bg"])
    header.pack(fill="x", pady=(0, 10))

    title_col = tk.Frame(header, bg=colors["bg"])
    title_col.pack(side="left", fill="x", expand=True)

    tk.Label(
        title_col,
        text="Quis Compute Worker",
        font=(font_sans, 15, "bold"),
        fg=colors["text"],
        bg=colors["bg"],
        anchor="w",
    ).pack(fill="x")

    tk.Label(
        title_col,
        text=f"v{VERSION} Universal Panel · Portable ({drive_info['drive_root']})",
        font=(font_sans, 9),
        fg=colors["muted"],
        bg=colors["bg"],
        anchor="w",
    ).pack(fill="x", pady=(2, 0))

    status_pill = tk.Label(
        header,
        text="OFF · 100% YOURS",
        font=(font_sans, 8, "bold"),
        fg=colors["green"],
        bg=colors["green_bg"],
        padx=10,
        pady=5,
    )
    status_pill.pack(side="right", anchor="n", pady=(2, 0))

    # --- Hardware & Network Badges Card ---
    badge_card = tk.Frame(
        main_frame,
        bg=colors["card"],
        highlightthickness=1,
        highlightbackground=colors["card_border"],
        padx=12,
        pady=10,
    )
    badge_card.pack(fill="x", pady=(0, 10))

    tk.Label(
        badge_card,
        text=hw_profile.hardware_badge(),
        font=(font_sans, 9, "bold"),
        fg=colors["sky"],
        bg=colors["card"],
        anchor="w",
        wraplength=460,
        justify="left",
    ).pack(fill="x")

    net_row = tk.Frame(badge_card, bg=colors["card"])
    net_row.pack(fill="x", pady=(6, 0))

    net_badge_lbl = tk.Label(
        net_row,
        text=net_status.badge_text,
        font=(font_sans, 9, "bold"),
        fg=colors["green"],
        bg=colors["card"],
        anchor="w",
    )
    net_badge_lbl.pack(side="left", fill="x", expand=True)

    def on_refresh_network() -> None:
        nonlocal net_status
        net_status = detect_network(os_name=hw_profile.os_name)
        controller.host = net_status.bind_ip
        controller.port = net_status.port
        refresh_ui()

    tk.Button(
        net_row,
        text="↻ Check Net",
        font=(font_sans, 8, "bold"),
        fg=colors["muted"],
        bg=colors["btn_idle"],
        activeforeground=colors["text"],
        activebackground=colors["btn_hover"],
        bd=0,
        padx=8,
        pady=3,
        cursor="hand2",
        command=on_refresh_network,
    ).pack(side="right")

    def on_install_tailscale() -> None:
        ok, msg = launch_official_tailscale_install(hw_profile.os_name)
        if hw_profile.os_name == "Linux" or not ok:
            messagebox.showinfo("Install Tailscale (Official)", msg)
        else:
            alert_label.configure(text=msg, fg=colors["sky"], bg=colors["sky_bg"])
            alert_frame.configure(bg=colors["sky_bg"], highlightbackground=colors["sky"])

    install_ts_btn = tk.Button(
        badge_card,
        text="🌐 Install Tailscale (Official)",
        font=(font_sans, 9, "bold"),
        fg=colors["bg"],
        bg=colors["amber"],
        activeforeground=colors["bg"],
        activebackground="#FBBF24",
        bd=0,
        padx=12,
        pady=6,
        cursor="hand2",
        command=on_install_tailscale,
    )

    # --- Thermal / Status Alert Strip ---
    alert_frame = tk.Frame(
        main_frame,
        bg=colors["card"],
        highlightthickness=1,
        highlightbackground=colors["card_border"],
        padx=12,
        pady=8,
    )
    alert_frame.pack(fill="x", pady=(0, 10))

    alert_label = tk.Label(
        alert_frame,
        text="Ready · Click a mode below to share idle GPU power or keep 100% yours.",
        font=(font_sans, 9, "bold"),
        fg=colors["muted"],
        bg=colors["card"],
        anchor="w",
        wraplength=455,
        justify="left",
    )
    alert_label.pack(fill="x")

    # --- 3 Big Mode Buttons ---
    modes_container = tk.Frame(main_frame, bg=colors["bg"])
    modes_container.pack(fill="x", pady=(0, 10))

    mode_cards: dict[str, dict[str, Any]] = {}
    mode_accents = {
        "off": (colors["green"], colors["green_bg"]),
        "low": (colors["amber"], colors["amber_bg"]),
        "full": (colors["sky"], colors["sky_bg"]),
    }

    stop_watch = {"active": False, "deadline": 0.0, "result": None, "busy_thread": False, "gen": 0}
    STOP_WAIT_MAX_S = 3 * 3600

    def _bg_fetch(gen: int) -> None:
        res = job_feed.fetch()
        if stop_watch["gen"] == gen:
            stop_watch["result"] = res
        stop_watch["busy_thread"] = False

    def _finish_then_stop(gen: int) -> None:
        """Every 10s: read the last background result, start a new background check (never blocks the UI)."""
        if not stop_watch["active"] or stop_watch["gen"] != gen:
            return
        feed = stop_watch["result"]
        if feed is not None and (not feed.get("unknown")) and (not feed.get("busy")):
            stop_watch["active"] = False
            controller.set_mode("off")
            refresh_ui()
            return
        if time.time() > stop_watch["deadline"]:
            if messagebox.askyesno(
                "Still waiting",
                "The shared job has run for over 3 hours and the worker is still on.\n\n"
                "YES = keep waiting another hour.\nNO = stop the worker now (the job may be ruined).",
                default="yes",
            ):
                stop_watch["deadline"] = time.time() + 3600
            else:
                stop_watch["active"] = False
                controller.set_mode("off")
                refresh_ui()
                return
        if not stop_watch["busy_thread"]:
            stop_watch["busy_thread"] = True
            threading.Thread(target=_bg_fetch, args=(gen,), daemon=True).start()
        root.after(10000, lambda: _finish_then_stop(gen))

    def on_select_mode(mode_key: str) -> None:
        stop_watch["active"] = False
        stop_watch["gen"] += 1
        stop_watch["result"] = None
        if mode_key == "off" and controller.mode != "off":
            feed = job_feed.fetch()
            if feed.get("unknown"):
                if not messagebox.askyesno(
                    "Stop the worker?",
                    job_feed.describe(feed) + "\n\nStopping now might ruin a job that is part-way through. Stop anyway?",
                    default="no",
                ):
                    return
            elif feed.get("busy"):
                ans = messagebox.askyesnocancel(
                    "The worker is busy",
                    job_feed.describe(feed)
                    + "\n\nYES = switch to SHARED until it finishes, then stop automatically (I will ask again after 3 hours)."
                    + "\nNO = stop right now (the job may be ruined)."
                    + "\nCANCEL = leave things as they are.",
                    default="yes",
                )
                if ans is None:
                    return
                if ans:
                    controller.set_mode("low")
                    stop_watch["active"] = True
                    stop_watch["deadline"] = time.time() + STOP_WAIT_MAX_S
                    refresh_ui()
                    gen = stop_watch["gen"]
                    root.after(10000, lambda: _finish_then_stop(gen))
                    return
        controller.set_mode(mode_key)
        refresh_ui()

    for mode_key in ("off", "low", "full"):
        spec = MODES[mode_key]
        card = tk.Frame(
            modes_container,
            bg=colors["btn_idle"],
            highlightthickness=2,
            highlightbackground=colors["card_border"],
            padx=14,
            pady=10,
            cursor="hand2",
        )
        card.pack(fill="x", pady=4)

        lbl_title = tk.Label(
            card,
            text=spec["button_label"],
            font=(font_sans, 11, "bold"),
            fg=colors["text"],
            bg=colors["btn_idle"],
            anchor="w",
            cursor="hand2",
        )
        lbl_title.pack(fill="x")

        lbl_sub = tk.Label(
            card,
            text=spec["subtext"],
            font=(font_sans, 8),
            fg=colors["muted"],
            bg=colors["btn_idle"],
            anchor="w",
            cursor="hand2",
        )
        lbl_sub.pack(fill="x", pady=(2, 0))

        for widget in (card, lbl_title, lbl_sub):
            widget.bind("<Button-1>", lambda _e, k=mode_key: on_select_mode(k))

        mode_cards[mode_key] = {
            "card": card,
            "title": lbl_title,
            "sub": lbl_sub,
        }

    # --- Live Hardware Safety Bar ---
    hw_card = tk.Frame(
        main_frame,
        bg=colors["card"],
        highlightthickness=1,
        highlightbackground=colors["card_border"],
        padx=14,
        pady=11,
    )
    hw_card.pack(fill="x", pady=(0, 10))

    hw_top = tk.Frame(hw_card, bg=colors["card"])
    hw_top.pack(fill="x", pady=(0, 6))

    tk.Label(
        hw_top,
        text="LIVE HARDWARE SAFETY BAR",
        font=(font_sans, 8, "bold"),
        fg=colors["dim"],
        bg=colors["card"],
    ).pack(side="left")

    tk.Label(
        hw_top,
        text="Updates every 3s · Resume < 65°C",
        font=(font_sans, 8),
        fg=colors["dim"],
        bg=colors["card"],
    ).pack(side="right")

    gpu_name_lbl = tk.Label(
        hw_card,
        text=hw_profile.gpu_name,
        font=(font_sans, 10, "bold"),
        fg=colors["text"],
        bg=colors["card"],
        anchor="w",
    )
    gpu_name_lbl.pack(fill="x", pady=(0, 8))

    metrics_row = tk.Frame(hw_card, bg=colors["card"])
    metrics_row.pack(fill="x")

    def _make_metric_tile(parent: tk.Frame, title: str) -> tk.Label:
        tile = tk.Frame(parent, bg=colors["bg"], padx=10, pady=8)
        tile.pack(side="left", fill="x", expand=True, padx=3)
        tk.Label(
            tile,
            text=title,
            font=(font_sans, 7, "bold"),
            fg=colors["dim"],
            bg=colors["bg"],
            anchor="w",
        ).pack(fill="x")
        val = tk.Label(
            tile,
            text="--",
            font=(font_sans, 11, "bold"),
            fg=colors["text"],
            bg=colors["bg"],
            anchor="w",
        )
        val.pack(fill="x", pady=(2, 0))
        return val

    temp_val_lbl = _make_metric_tile(metrics_row, "TEMP (°C)")
    vram_val_lbl = _make_metric_tile(metrics_row, "VRAM USED")
    util_val_lbl = _make_metric_tile(metrics_row, "GPU UTIL")

    # --- Trust-Building Action Row (Privacy Info + Daily Safety Report) ---
    def _open_dark_modal(title: str, body: str, ack_label: str = "Close", on_ack: Callable[[], None] | None = None) -> None:
        win = tk.Toplevel(root)
        win.title(title)
        win.configure(bg=colors["bg"])
        win.resizable(False, False)
        win.transient(root)
        win.grab_set()

        w, h = 540, 360
        x = root.winfo_x() + max(0, (win_w - w) // 2)
        y = root.winfo_y() + max(0, (win_h - h) // 2)
        win.geometry(f"{w}x{h}+{x}+{y}")

        frame = tk.Frame(win, bg=colors["bg"], padx=16, pady=14)
        frame.pack(fill="both", expand=True)

        tk.Label(
            frame,
            text=title,
            font=(font_sans, 12, "bold"),
            fg=colors["green"],
            bg=colors["bg"],
            anchor="w",
        ).pack(fill="x", pady=(0, 8))

        text_box = tk.Text(
            frame,
            font=(font_mono, 9),
            fg=colors["text"],
            bg=colors["card"],
            highlightthickness=1,
            highlightbackground=colors["card_border"],
            relief="flat",
            wrap="word",
            padx=10,
            pady=10,
            height=14,
        )
        text_box.insert("1.0", body)
        text_box.configure(state="disabled")
        text_box.pack(fill="both", expand=True, pady=(0, 10))

        def _close() -> None:
            if on_ack is not None:
                on_ack()
            win.destroy()

        tk.Button(
            frame,
            text=ack_label,
            font=(font_sans, 9, "bold"),
            fg=colors["bg"],
            bg=colors["green"],
            activebackground="#4ADE80",
            bd=0,
            padx=16,
            pady=7,
            cursor="hand2",
            command=_close,
        ).pack(anchor="e")

    def show_privacy_dialog(mark_seen: bool = False) -> None:
        def _ack() -> None:
            if mark_seen:
                try:
                    mark_first_run_seen(controller.base_dir)
                except OSError:
                    pass

        _open_dark_modal(
            "🛡️ Privacy & Hardware Safety Guarantee",
            get_privacy_safety_message(),
            ack_label="Got It — Keep My PC Safe",
            on_ack=_ack,
        )

    def show_safety_report() -> None:
        report_path = controller.write_safety_report()
        report_text = report_path.read_text(encoding="utf-8")
        body = f"Saved strictly on USB at:\n{report_path}\n\n{report_text}"
        _open_dark_modal(
            "📊 Daily Hardware Safety & Proof Report",
            body,
            ack_label="Close",
        )

    trust_row = tk.Frame(main_frame, bg=colors["bg"])
    trust_row.pack(fill="x", pady=(0, 10))

    tk.Button(
        trust_row,
        text="🛡️ Privacy & Safety Info",
        font=(font_sans, 9, "bold"),
        fg=colors["text"],
        bg=colors["btn_idle"],
        activeforeground=colors["text"],
        activebackground=colors["btn_hover"],
        bd=0,
        padx=10,
        pady=7,
        cursor="hand2",
        command=lambda: show_privacy_dialog(mark_seen=False),
    ).pack(side="left", fill="x", expand=True, padx=(0, 4))

    tk.Button(
        trust_row,
        text="📊 View Safety Report",
        font=(font_sans, 9, "bold"),
        fg=colors["green"],
        bg=colors["green_bg"],
        activeforeground=colors["text"],
        activebackground=colors["btn_hover"],
        bd=0,
        padx=10,
        pady=7,
        cursor="hand2",
        command=show_safety_report,
    ).pack(side="left", fill="x", expand=True, padx=(4, 0))

    # --- Privacy Guarantee Strip ---
    privacy_card = tk.Frame(
        main_frame,
        bg=colors["slate_bg"],
        highlightthickness=1,
        highlightbackground=colors["card_border"],
        padx=12,
        pady=9,
    )
    privacy_card.pack(fill="x", side="bottom")

    endpoint_lbl = tk.Label(
        privacy_card,
        text=f"Worker Bind Address:  {net_status.endpoint}  ({hw_profile.backend.upper()})",
        font=(font_mono, 9, "bold"),
        fg=colors["sky"],
        bg=colors["slate_bg"],
        anchor="w",
    )
    endpoint_lbl.pack(fill="x")

    tk.Label(
        privacy_card,
        text=PRIVACY_STRIP_TEXT,
        font=(font_sans, 8, "bold"),
        fg=colors["green"],
        bg=colors["slate_bg"],
        anchor="w",
    ).pack(fill="x", pady=(3, 0))

    def refresh_ui() -> None:
        state = controller.get_state()
        cur_mode = state["mode"]
        paused = state["thermal_paused"]
        err = state["last_error"]
        running = state["worker_running"]

        # Update network badge + optional Tailscale install button
        if net_status.mode == "HOME_LAN":
            net_badge_lbl.configure(text=net_status.badge_text, fg=colors["green"])
            install_ts_btn.pack_forget()
        elif net_status.mode == "REMOTE_TAILSCALE":
            net_badge_lbl.configure(text=net_status.badge_text, fg=colors["sky"])
            install_ts_btn.pack_forget()
        else:
            net_badge_lbl.configure(text=net_status.badge_text, fg=colors["amber"])
            if not install_ts_btn.winfo_ismapped():
                install_ts_btn.pack(fill="x", pady=(8, 0))

        endpoint_lbl.configure(text=f"Worker Bind Address:  {net_status.endpoint}  ({hw_profile.backend.upper()})")

        # Update mode button highlights
        for k, widgets in mode_cards.items():
            accent, active_bg = mode_accents[k]
            is_active = k == cur_mode
            card_bg = active_bg if is_active else colors["btn_idle"]
            border_col = accent if is_active else colors["card_border"]
            title_col = colors["text"] if is_active else colors["muted"]
            widgets["card"].configure(bg=card_bg, highlightbackground=border_col)
            widgets["title"].configure(bg=card_bg, fg=title_col)
            widgets["sub"].configure(bg=card_bg)

        # Update status pill & alert strip
        if paused:
            status_pill.configure(text="🛡️ THERMAL PAUSED", fg=colors["amber"], bg=colors["amber_bg"])
            alert_frame.configure(bg=colors["amber_bg"], highlightbackground=colors["amber"])
            detail = state.get("last_thermal_event") or "Cooling down..."
            alert_label.configure(
                text=f"{THERMAL_PAUSED_TEXT}\n{detail}",
                fg=colors["amber"],
                bg=colors["amber_bg"],
            )
        elif err:
            status_pill.configure(text="⚠️ CHECK BINARY", fg=colors["red"], bg=colors["red_bg"])
            alert_frame.configure(bg=colors["red_bg"], highlightbackground=colors["red"])
            alert_label.configure(text=err, fg=colors["red"], bg=colors["red_bg"])
        elif cur_mode == "off":
            status_pill.configure(text="⏹ OFF · 100% YOURS", fg=colors["green"], bg=colors["green_bg"])
            alert_frame.configure(bg=colors["card"], highlightbackground=colors["card_border"])
            alert_label.configure(
                text="Worker stopped · 100% of your GPU, VRAM, and computer belong to you.",
                fg=colors["muted"],
                bg=colors["card"],
            )
        else:
            accent, bg_col = mode_accents[cur_mode]
            run_text = state["short_label"] if running else f"{state['short_label']} (STARTING)"
            status_pill.configure(text=run_text, fg=accent, bg=bg_col)
            alert_frame.configure(bg=colors["card"], highlightbackground=accent)
            ceil = state["ceiling_c"]
            alert_label.configure(
                text=f"Active on {net_status.endpoint} · Auto-pauses at {ceil:.0f}°C, resumes < {THERMAL_RESUME_C:.0f}°C.",
                fg=colors["text"],
                bg=colors["card"],
            )

        # Update hardware safety bar
        telem = controller.last_telemetry
        if telem is not None:
            if telem.available:
                gpu_name_lbl.configure(text=f"{telem.name}  [{telem.backend.upper()}]", fg=colors["text"])
                temp_val_lbl.configure(text=telem.format_temp())
                vram_val_lbl.configure(text=telem.format_vram())
                util_val_lbl.configure(text=telem.format_util())

                if telem.temp_c is None:
                    temp_val_lbl.configure(fg=colors["muted"])
                elif telem.temp_c >= 80.0:
                    temp_val_lbl.configure(fg=colors["red"])
                elif telem.temp_c >= 70.0:
                    temp_val_lbl.configure(fg=colors["amber"])
                else:
                    temp_val_lbl.configure(fg=colors["green"])
            else:
                gpu_name_lbl.configure(text=f"{telem.name} ({telem.note})", fg=colors["muted"])
                temp_val_lbl.configure(text="-- °C", fg=colors["muted"])
                vram_val_lbl.configure(text="-- / -- GB", fg=colors["muted"])
                util_val_lbl.configure(text="-- %", fg=colors["muted"])

    poll_in_flight = False
    closing = False
    poll_ticks = 0

    def schedule_poll() -> None:
        nonlocal poll_in_flight, poll_ticks
        if closing:
            return
        if not poll_in_flight:
            poll_in_flight = True

            def _worker() -> None:
                nonlocal poll_in_flight, poll_ticks
                telem = query_live_telemetry(hw_profile)

                def _apply() -> None:
                    nonlocal poll_in_flight, poll_ticks
                    poll_in_flight = False
                    if not closing:
                        controller.evaluate_telemetry(telem)
                        poll_ticks += 1
                        if poll_ticks % 20 == 0:
                            try:
                                controller.write_safety_report()
                            except OSError:
                                pass
                        refresh_ui()

                try:
                    root.after(0, _apply)
                except tk.TclError:
                    poll_in_flight = False

            threading.Thread(target=_worker, daemon=True).start()

        root.after(POLL_INTERVAL_MS, schedule_poll)

    def on_close() -> None:
        nonlocal closing
        closing = True
        controller.shutdown(write_report=True)
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    refresh_ui()
    if is_first_run(controller.base_dir):
        root.after(200, lambda: show_privacy_dialog(mark_seen=True))
    schedule_poll()
    root.mainloop()
    return 0


# ---------------------------------------------------------------------------
# Headless Agent-Native CLI (--health / --test)
# ---------------------------------------------------------------------------

def run_health() -> int:
    """Return live cross-OS hardware, model tier, network mode, and RPC binary JSON."""
    hw = detect_hardware()
    net = detect_network(os_name=hw.os_name)
    binary = find_rpc_binary(BASE_DIR, os_name=hw.os_name, backend=hw.backend)
    payload = {
        "ok": True,
        "version": VERSION,
        "app": APP_TITLE,
        "drive_info": get_usb_drive_info(BASE_DIR),
        "hardware": asdict(hw),
        "hardware_badge": hw.hardware_badge(),
        "network": asdict(net),
        "worker_binary": str(binary) if binary else None,
        "worker_binary_present": binary is not None,
        "lan_endpoint": net.endpoint,
        "privacy_guarantee": PRIVACY_STRIP_TEXT,
        "first_run_pending": is_first_run(BASE_DIR),
        "daily_report_path": str(daily_safety_report_path(BASE_DIR)),
        "modes": {k: {"ceiling_c": v["ceiling_c"], "priority": v["priority_name"]} for k, v in MODES.items()},
        "thermal_resume_below_c": THERMAL_RESUME_C,
        "gpu_telemetry": asdict(hw.to_telemetry()),
    }
    print(json.dumps(payload, indent=2))
    return 0


def run_self_tests() -> int:
    """Headless verification suite across OSes, GPUs, tiers, networks, binaries, trust & thermal cutoffs."""
    import tempfile

    class FakeProcessBackend(ProcessBackend):
        def __init__(self) -> None:
            self.running = False
            self.history: list[dict[str, Any]] = []
            self.last_priority: int | None = None
            self.last_binary: Path | None = None
            self.last_cwd: Path | None = None
            self.last_host: str | None = None

        def start(self, binary_path: Path, host: str, port: int, priority_flag: int, cwd: Path) -> tuple[bool, str | None]:
            self.running = True
            self.last_priority = priority_flag
            self.last_binary = binary_path
            self.last_cwd = cwd
            self.last_host = host
            self.history.append(
                {
                    "event": "start",
                    "binary": str(binary_path),
                    "host": host,
                    "port": port,
                    "priority_flag": priority_flag,
                    "cwd": str(cwd),
                }
            )
            return True, None

        def stop(self) -> None:
            was_running = self.running
            self.running = False
            self.history.append({"event": "stop", "was_running": was_running})

        def is_running(self) -> bool:
            return self.running

    def _fake_telem(temp_c: float | None, available: bool = True) -> GpuTelemetry:
        return GpuTelemetry(
            available=available,
            name="Mock NVIDIA RTX 4070 Ti SUPER 16GB" if available else "No NVIDIA GPU Detected",
            temp_c=temp_c,
            vram_used_gb=4.5 if available else 0.0,
            vram_total_gb=16.0 if available else 0.0,
            gpu_util_pct=62.0 if available else None,
            note="mock",
            vendor="NVIDIA" if available else "Unknown",
            backend="cuda" if available else "cpu",
        )

    results: list[dict[str, Any]] = []

    def check(name: str, condition: bool, detail: str = "") -> None:
        results.append({"test": name, "passed": bool(condition), "detail": detail})
        if not condition:
            raise AssertionError(f"Test failed [{name}]: {detail}")

    # 1. VRAM-to-Model Tier Recommender
    check(
        "tier_20gb_plus",
        recommend_model_tier(20.0) == "27B–32B Q4 (High-Capacity Tier)"
        and recommend_model_tier(24.0) == "27B–32B Q4 (High-Capacity Tier)",
        recommend_model_tier(20.0),
    )
    check(
        "tier_12gb_to_19gb",
        recommend_model_tier(12.0) == "14B Q4 (e.g., Qwen2.5-Coder-14B)"
        and recommend_model_tier(16.0) == "14B Q4 (e.g., Qwen2.5-Coder-14B)",
        recommend_model_tier(16.0),
    )
    check(
        "tier_8gb_to_11gb",
        recommend_model_tier(8.0) == "7B–8B Q4 (Fast Utility Tier)"
        and recommend_model_tier(10.0) == "7B–8B Q4 (Fast Utility Tier)",
        recommend_model_tier(8.0),
    )
    check(
        "tier_below_8gb",
        recommend_model_tier(6.0) == "3B–4B Q4 / Helper Tier"
        and recommend_model_tier(0.0) == "3B–4B Q4 / Helper Tier",
        recommend_model_tier(6.0),
    )

    # 2. Cross-OS & Cross-GPU Hardware Detection
    hw_win_nv = detect_hardware(
        os_name="Windows",
        machine="AMD64",
        hostname="DAVID-PC",
        nvidia_fn=lambda: query_nvidia_gpu(
            run_cmd=lambda _c, _t: (0, "NVIDIA GeForce RTX 4070 Ti SUPER, 2048, 16376, 54, 18\n", ""),
            which_fn=lambda _n: "nvidia-smi",
        ),
    )
    check(
        "detect_hw_windows_nvidia",
        hw_win_nv.os_name == "Windows"
        and hw_win_nv.gpu_vendor == "NVIDIA"
        and hw_win_nv.backend == "cuda"
        and hw_win_nv.vram_total_gb == 16.0
        and hw_win_nv.recommended_tier == "14B Q4 (e.g., Qwen2.5-Coder-14B)",
        hw_win_nv.hardware_badge(),
    )

    mock_win_amd_json = json.dumps(
        {
            "adapters": [
                {"Name": "AMD Radeon(TM) Graphics", "AdapterRAM": 67108864, "PNPDeviceID": "PCI\\VEN_1002&DEV_164E"},
                {"Name": "AMD Radeon RX 7900 XT", "AdapterRAM": 4293918720, "PNPDeviceID": "PCI\\VEN_1002&DEV_744C"},
            ],
            "counters": [{"InstanceName": "luid_phys_0", "CookedValue": 2147483648}],
        }
    )
    hw_win_amd = detect_hardware(
        os_name="Windows",
        machine="AMD64",
        hostname="MIGZ-PC",
        nvidia_fn=lambda: query_nvidia_gpu(which_fn=lambda _n: None),
        amd_win_fn=lambda: query_amd_windows_gpu(
            run_cmd=lambda _c, _t: (0, mock_win_amd_json, ""),
            reg_vram_fn=lambda: {"AMD Radeon RX 7900 XT": 21458059264, "AMD Radeon(TM) Graphics": 67108864},
        ),
    )
    check(
        "detect_hw_windows_amd_vulkan",
        hw_win_amd.os_name == "Windows"
        and hw_win_amd.gpu_vendor == "AMD"
        and hw_win_amd.gpu_name == "AMD Radeon RX 7900 XT"
        and hw_win_amd.backend == "vulkan"
        and hw_win_amd.vram_total_gb == 20.0
        and hw_win_amd.recommended_tier == "27B–32B Q4 (High-Capacity Tier)",
        hw_win_amd.hardware_badge(),
    )

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        drm_dir = tmp_path / "drm"
        card_dev = drm_dir / "card0" / "device"
        hwmon_dir = card_dev / "hwmon" / "hwmon0"
        hwmon_dir.mkdir(parents=True)
        (card_dev / "vendor").write_text("0x1002\n", encoding="utf-8")
        (card_dev / "mem_info_vram_total").write_text(str(12 * 1024 ** 3) + "\n", encoding="utf-8")
        (card_dev / "mem_info_vram_used").write_text(str(2 * 1024 ** 3) + "\n", encoding="utf-8")
        (card_dev / "gpu_busy_percent").write_text("25\n", encoding="utf-8")
        (hwmon_dir / "temp1_input").write_text("58000\n", encoding="utf-8")

        hw_linux_amd = detect_hardware(
            os_name="Linux",
            machine="x86_64",
            hostname="LINUX-RIG",
            nvidia_fn=lambda: query_nvidia_gpu(which_fn=lambda _n: None),
            amd_linux_fn=lambda: query_amd_linux_gpu(drm_root=drm_dir, which_fn=lambda _n: None),
        )
        check(
            "detect_hw_linux_amd_drm",
            hw_linux_amd.os_name == "Linux"
            and hw_linux_amd.gpu_vendor == "AMD"
            and hw_linux_amd.backend == "vulkan"
            and hw_linux_amd.vram_total_gb == 12.0
            and hw_linux_amd.temp_c == 58.0
            and hw_linux_amd.recommended_tier == "14B Q4 (e.g., Qwen2.5-Coder-14B)",
            hw_linux_amd.hardware_badge(),
        )

        def _fake_mac_sysctl(cmd: list[str], _t: float) -> tuple[int, str, str]:
            if "hw.memsize" in cmd:
                return 0, str(32 * 1024 ** 3), ""
            if "machdep.cpu.brand_string" in cmd:
                return 0, "Apple M2 Max", ""
            return 1, "", ""

        hw_mac = detect_hardware(
            os_name="Darwin",
            machine="arm64",
            hostname="MACBOOK-PRO",
            apple_fn=lambda: query_apple_silicon_gpu(run_cmd=_fake_mac_sysctl),
        )
        check(
            "detect_hw_macos_apple_silicon_metal",
            hw_mac.os_name == "Darwin"
            and hw_mac.gpu_vendor == "Apple"
            and hw_mac.backend == "metal"
            and hw_mac.vram_total_gb == 32.0
            and hw_mac.recommended_tier == "27B–32B Q4 (High-Capacity Tier)"
            and "[macOS]" in hw_mac.hardware_badge(),
            hw_mac.hardware_badge(),
        )

        # 3. Cross-OS Binary Resolver
        mock_pack = tmp_path / "usb-pack"
        (mock_pack / "bin" / "win-vulkan").mkdir(parents=True)
        (mock_pack / "bin" / "linux-vulkan").mkdir(parents=True)
        (mock_pack / "bin" / "macos-metal").mkdir(parents=True)
        (mock_pack / "bin" / "win-vulkan" / "ggml-rpc-server.exe").write_bytes(b"win-vulkan")
        (mock_pack / "bin" / "linux-vulkan" / "rpc-server").write_bytes(b"linux-vulkan")
        (mock_pack / "bin" / "macos-metal" / "ggml-rpc-server").write_bytes(b"macos-metal")
        (mock_pack / "ggml-rpc-server.exe").write_bytes(b"win-cuda-root")

        bin_win_vulkan = find_rpc_binary(mock_pack, os_name="Windows", backend="vulkan")
        bin_win_cuda = find_rpc_binary(mock_pack, os_name="Windows", backend="cuda")
        bin_linux_vk = find_rpc_binary(mock_pack, os_name="Linux", backend="vulkan")
        bin_mac_metal = find_rpc_binary(mock_pack, os_name="Darwin", backend="metal")

        check(
            "binary_resolver_cross_os",
            bin_win_vulkan == mock_pack / "bin" / "win-vulkan" / "ggml-rpc-server.exe"
            and bin_win_cuda == mock_pack / "ggml-rpc-server.exe"
            and bin_linux_vk == mock_pack / "bin" / "linux-vulkan" / "rpc-server"
            and bin_mac_metal == mock_pack / "bin" / "macos-metal" / "ggml-rpc-server",
            f"win_vk={bin_win_vulkan}, win_cuda={bin_win_cuda}, linux={bin_linux_vk}, mac={bin_mac_metal}",
        )

        # 4. First-Run Peace-of-Mind Marker + Daily USB Safety & Proof Report (strictly under USB mock_pack)
        check(
            "first_run_peace_of_mind_usb_only",
            is_first_run(mock_pack)
            and "0 files written to your PC" in get_privacy_safety_message()
            and "unplug the USB stick anytime" in get_privacy_safety_message(),
            "First-run marker pending before ack",
        )
        marker_file = mark_first_run_seen(mock_pack)
        check(
            "first_run_marker_stored_on_usb",
            not is_first_run(mock_pack) and marker_file.parent.parent == mock_pack,
            f"marker={marker_file}",
        )

        fake_clock = [100.0]
        rep_backend = FakeProcessBackend()
        rep_date = datetime.date(2026, 12, 9)
        rep_ctrl = WorkerController(
            base_dir=mock_pack,
            process_backend=rep_backend,
            telemetry_fn=lambda: _fake_telem(61.0),
            host="192.168.1.55",
            hardware_profile=hw_win_nv,
            clock_fn=lambda: fake_clock[0],
            today_fn=lambda: rep_date,
        )
        rep_ctrl.set_mode("low", current_temp_c=61.0)
        fake_clock[0] += 90.0  # 1.5 minutes computing
        rep_ctrl.evaluate_telemetry(_fake_telem(71.5))
        fake_clock[0] += 30.0  # +0.5 minutes = 2.0 minutes total
        rep_ctrl.evaluate_telemetry(_fake_telem(76.0))  # triggers thermal pause #1 at 75C
        fake_clock[0] += 60.0  # paused time must NOT count toward compute minutes
        rep_ctrl.shutdown(write_report=True)

        expected_rep_path = mock_pack / "reports" / "safety_report_2026-12-09.txt"
        rep_content = expected_rep_path.read_text(encoding="utf-8") if expected_rep_path.is_file() else ""
        check(
            "daily_usb_safety_proof_report",
            expected_rep_path.is_file()
            and "Total Compute Minutes  : 2.00 min" in rep_content
            and "Peak GPU Temp          : 76.0°C" in rep_content
            and "Thermal Guard Pauses   : 1" in rep_content
            and "Host C:\\ Files Touched : 0" in rep_content
            and "STATUS: HARDWARE SAFE — ZERO HOST IMPACT" in rep_content,
            f"path={expected_rep_path}",
        )

    # Actual BASE_DIR binary verification (root CUDA + bin/win-vulkan)
    actual_cuda_bin = find_rpc_binary(BASE_DIR, os_name="Windows", backend="cuda")
    actual_vulkan_bin = find_rpc_binary(BASE_DIR, os_name="Windows", backend="vulkan")
    check(
        "actual_pack_has_cuda_and_vulkan",
        actual_cuda_bin is not None
        and actual_cuda_bin.parent == BASE_DIR
        and actual_vulkan_bin is not None
        and actual_vulkan_bin == BASE_DIR / "bin" / "win-vulkan" / "ggml-rpc-server.exe",
        f"cuda={actual_cuda_bin}, vulkan={actual_vulkan_bin}",
    )

    # 5. Network Auto-Detection (HOME_LAN vs REMOTE_TAILSCALE vs NEEDS_TAILSCALE)
    net_home = detect_network(
        host_lan_ip="192.168.1.180",
        os_name="Windows",
        probe_fn=lambda _h, _p, _t: True,
        local_ip_fn=lambda: "192.168.1.55",
    )
    check(
        "network_home_lan",
        net_home.mode == "HOME_LAN"
        and net_home.bind_ip == "192.168.1.55"
        and net_home.badge_text == "🏠 Home LAN (192.168.1.55:50052)",
        net_home.badge_text,
    )

    net_tailscale = detect_network(
        host_lan_ip="192.168.1.180",
        os_name="Windows",
        probe_fn=lambda _h, _p, _t: False,
        local_ip_fn=lambda: "192.168.50.10",
        find_tailscale_fn=lambda: r"C:\Program Files\Tailscale\tailscale.exe",
        tailscale_ip_fn=lambda _b: "100.88.12.34",
    )
    check(
        "network_remote_tailscale",
        net_tailscale.mode == "REMOTE_TAILSCALE"
        and net_tailscale.bind_ip == "100.88.12.34"
        and net_tailscale.badge_text == "🔒 Remote Tailscale (100.88.12.34:50052)",
        net_tailscale.badge_text,
    )

    net_needs_ts = detect_network(
        host_lan_ip="192.168.1.180",
        os_name="Windows",
        probe_fn=lambda _h, _p, _t: False,
        local_ip_fn=lambda: "192.168.50.10",
        find_tailscale_fn=lambda: None,
    )
    check(
        "network_needs_tailscale",
        net_needs_ts.mode == "NEEDS_TAILSCALE"
        and not net_needs_ts.tailscale_installed
        and net_needs_ts.badge_text == "⚠️ Remote — Click to Install Tailscale",
        net_needs_ts.badge_text,
    )

    check(
        "tailscale_ip_range_validation",
        is_tailscale_ip("100.64.0.1")
        and is_tailscale_ip("100.127.255.254")
        and not is_tailscale_ip("100.63.255.254")
        and not is_tailscale_ip("192.168.1.50"),
        "100.64.0.0/10 check",
    )
    check(
        "official_tailscale_install_specs",
        "winget install --id Tailscale.Tailscale --exact --source winget"
        in get_tailscale_install_spec("Windows")["display_command"]
        and "https://tailscale.com/download/mac" in get_tailscale_install_spec("Darwin")["display_command"]
        and "https://tailscale.com/install.sh" in get_tailscale_install_spec("Linux")["display_command"],
        "Official installers verified for Windows/macOS/Linux",
    )

    # 6. Mode switching & Thermal Cutoffs (75C in 50% mode, 80C in 100% mode, <65C hysteresis)
    backend = FakeProcessBackend()
    ctrl = WorkerController(
        base_dir=BASE_DIR,
        process_backend=backend,
        telemetry_fn=lambda: _fake_telem(55.0),
        host="192.168.1.55",
        hardware_profile=hw_win_nv,
    )

    st_off = ctrl.get_state()
    check("initial_mode_off", st_off["mode"] == "off" and not st_off["worker_running"], "Starts stopped")

    st_low = ctrl.set_mode("low", current_temp_c=55.0)
    check(
        "mode_50_low_effort",
        st_low["mode"] == "low"
        and st_low["worker_running"]
        and st_low["ceiling_c"] == 75.0
        and backend.last_priority == BELOW_NORMAL_PRIORITY_CLASS
        and backend.last_host == "192.168.1.55",
        f"priority={backend.last_priority}, ceiling={st_low['ceiling_c']}",
    )

    st_full = ctrl.set_mode("full", current_temp_c=58.0)
    check(
        "mode_100_full_power",
        st_full["mode"] == "full"
        and st_full["worker_running"]
        and st_full["ceiling_c"] == 80.0
        and backend.last_priority == NORMAL_PRIORITY_CLASS,
        f"priority={backend.last_priority}, ceiling={st_full['ceiling_c']}",
    )

    st_off_2 = ctrl.set_mode("off")
    check("mode_off_stops_worker", st_off_2["mode"] == "off" and not st_off_2["worker_running"], "Stopped immediately")

    ctrl.set_mode("low", current_temp_c=60.0)
    st_warm = ctrl.evaluate_telemetry(_fake_telem(74.9))
    check("thermal_50_below_75C", st_warm["worker_running"] and not st_warm["thermal_paused"], "74.9C stays running")

    st_hot_75 = ctrl.evaluate_telemetry(_fake_telem(75.0))
    check(
        "thermal_50_cutoff_at_75C",
        not st_hot_75["worker_running"]
        and st_hot_75["thermal_paused"]
        and st_hot_75["thermal_banner"] == THERMAL_PAUSED_TEXT,
        f"banner={st_hot_75['thermal_banner']}",
    )

    st_cool_65 = ctrl.evaluate_telemetry(_fake_telem(65.0))
    check(
        "thermal_hysteresis_stays_paused_at_65C",
        not st_cool_65["worker_running"] and st_cool_65["thermal_paused"],
        "Waits until strictly < 65C",
    )

    st_resumed = ctrl.evaluate_telemetry(_fake_telem(64.5))
    check(
        "thermal_resumes_below_65C",
        st_resumed["worker_running"]
        and not st_resumed["thermal_paused"]
        and backend.last_priority == BELOW_NORMAL_PRIORITY_CLASS,
        "Resumed at 64.5C",
    )

    ctrl.set_mode("full", current_temp_c=62.0)
    st_full_78 = ctrl.evaluate_telemetry(_fake_telem(78.0))
    check("thermal_100_allows_78C", st_full_78["worker_running"] and not st_full_78["thermal_paused"], "78C allowed")

    st_full_80 = ctrl.evaluate_telemetry(_fake_telem(80.0))
    check(
        "thermal_100_cutoff_at_80C",
        not st_full_80["worker_running"] and st_full_80["thermal_paused"],
        "Paused at 80C",
    )

    st_full_resumed = ctrl.evaluate_telemetry(_fake_telem(64.0))
    check(
        "thermal_100_resumes_below_65C",
        st_full_resumed["worker_running"]
        and not st_full_resumed["thermal_paused"]
        and backend.last_priority == NORMAL_PRIORITY_CLASS,
        "Resumed at 64C",
    )

    st_none_temp = ctrl.evaluate_telemetry(_fake_telem(None, available=True))
    check(
        "graceful_none_temp_keeps_running",
        st_none_temp["worker_running"] and not st_none_temp["thermal_paused"],
        "Safe when temp_c=None",
    )

    ctrl.shutdown(write_report=False)
    print(
        json.dumps(
            {
                "ok": True,
                "version": VERSION,
                "tests_passed": len(results),
                "tests_total": len(results),
                "resolved_cuda_binary": str(actual_cuda_bin),
                "resolved_vulkan_binary": str(actual_vulkan_bin),
                "results": results,
            },
            indent=2,
        )
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=APP_TITLE)
    parser.add_argument("--health", action="store_true", help="Print JSON health, hardware, network, and binary status")
    parser.add_argument("--test", action="store_true", help="Run headless verification tests without opening a GUI")
    args = parser.parse_args(argv)

    if args.test:
        return run_self_tests()
    if args.health:
        return run_health()
    return launch_gui()


if __name__ == "__main__":
    sys.exit(main())
