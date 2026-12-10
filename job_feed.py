"""Client for the main PC's read-only job status feed. Fails safe: any problem means 'unknown'.

Reads host + token from job_feed.json next to this file (never committed):
  {"host": "192.168.1.180", "port": 8191, "token": "..."}
"""
import json, pathlib, subprocess, urllib.request

CFG = pathlib.Path(__file__).parent / "job_feed.json"


def rpc_clients_connected(ports=(50052, 50053)):
    """True if any non-listening TCP socket (v4 or v6, any state) exists on the worker ports; None if unreadable.
    Language-independent: LISTEN rows have a remote address ending in ':0', every real connection does not."""
    try:
        out = subprocess.run(["netstat", "-an"], capture_output=True, text=True, timeout=3).stdout
    except Exception:
        return None
    if not out:
        return None
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[0].upper().startswith("TCP"):
            local, remote = parts[1], parts[2]
            if any(local.endswith(":%d" % p) for p in ports) and not remote.endswith(":0"):
                return True
    return False


def fetch(timeout=1.5):
    """Feed answer, but never claim 'idle' while a client is connected: treat that as unknown (safe default)."""
    d = _fetch_feed(timeout)
    if d.get("no_writer"):
        # nothing on the main PC reports jobs yet, so "idle" would be a guess: always treat as unknown
        return {"unknown": True, "why": "main PC is not reporting jobs yet"}
    if not d.get("unknown") and not d.get("busy"):
        if rpc_clients_connected() is not False:
            return {"unknown": True, "why": "feed says idle but a client is connected (or connections unreadable)"}
    return d


def _fetch_feed(timeout=1.5):
    """Return a dict like {'busy': True, 'desc': ..., 'est_left_s': ...}, or {'unknown': True}."""
    try:
        cfg = json.loads(CFG.read_text(encoding="utf-8"))
        req = urllib.request.Request(f"http://{cfg['host']}:{int(cfg.get('port', 8191))}/job",
                                     headers={"X-Quis-Token": cfg["token"]})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = json.loads(r.read().decode())
        return d if isinstance(d, dict) else {"unknown": True}
    except Exception:
        return {"unknown": True}


def describe(d):
    """Plain-English summary for the stop prompt."""
    if d.get("unknown"):
        return "I can't see what the main PC is running, so I can't tell you how long it needs."
    if not d.get("busy"):
        return "Nothing is running right now. Safe to stop."
    try:
        left = int(d.get("est_left_s", 0))
    except (TypeError, ValueError):
        return "Running a job, but the time left is unknown."
    mins = f"about {max(1, round(left / 60))} min" if left >= 60 else f"under 1 min" if left > 0 else "should be finishing now"
    over = " (running longer than estimated)" if d.get("overrun") else ""
    return f"Running: {d.get('desc', 'a compute job')}. Time left: {mins}{over}."
