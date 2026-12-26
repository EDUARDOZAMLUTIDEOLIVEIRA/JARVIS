"""Consulta leve de informações do sistema e processos no PC Principal (sem tocar na GPU)."""

from __future__ import annotations

import platform
import socket
import time
from typing import Any

import psutil

from shared.runtime import detect_lan_ipv4s


def get_system_info() -> dict[str, Any]:
    """Coleta métricas leves de CPU, RAM, disco e uptime via psutil."""
    cpu_percent = psutil.cpu_percent(interval=0.15)
    vm = psutil.virtual_memory()
    boot_time = psutil.boot_time()
    uptime_seconds = max(0, int(time.time() - boot_time))

    disks: list[dict[str, Any]] = []
    for part in psutil.disk_partitions(all=False):
        if "cdrom" in part.opts.lower() or not part.fstype:
            continue
        try:
            usage = psutil.disk_usage(part.mountpoint)
        except OSError:
            continue
        disks.append(
            {
                "mount": part.mountpoint,
                "fstype": part.fstype,
                "total_gb": round(usage.total / (1024**3), 1),
                "used_gb": round(usage.used / (1024**3), 1),
                "free_gb": round(usage.free / (1024**3), 1),
                "percent": round(usage.percent, 1),
            }
        )

    battery_info: dict[str, Any] | None = None
    try:
        bat = psutil.sensors_battery()
        if bat is not None:
            battery_info = {
                "percent": round(bat.percent, 1),
                "plugged": bool(bat.power_plugged),
            }
    except Exception:
        battery_info = None

    net_io: dict[str, Any] = {}
    try:
        counters = psutil.net_io_counters()
        if counters is not None:
            net_io = {
                "bytes_sent_mb": round(counters.bytes_sent / (1024**2), 1),
                "bytes_recv_mb": round(counters.bytes_recv / (1024**2), 1),
            }
    except Exception:
        net_io = {}

    return {
        "hostname": socket.gethostname(),
        "os": f"{platform.system()} {platform.release()}",
        "os_version": platform.version(),
        "architecture": platform.machine(),
        "lan_ips": detect_lan_ipv4s(),
        "uptime_seconds": uptime_seconds,
        "cpu": {
            "percent": round(cpu_percent, 1),
            "cores_physical": psutil.cpu_count(logical=False) or 0,
            "cores_logical": psutil.cpu_count(logical=True) or 0,
        },
        "memory": {
            "total_gb": round(vm.total / (1024**3), 2),
            "used_gb": round(vm.used / (1024**3), 2),
            "available_gb": round(vm.available / (1024**3), 2),
            "percent": round(vm.percent, 1),
        },
        "disks": disks,
        "network": net_io,
        "battery": battery_info,
        "gpu_used_by_jarvis": False,
        "ai_loaded": False,
    }


def list_processes(query: str = "", sort_by: str = "memory", limit: int = 25) -> dict[str, Any]:
    """Lista processos em execução no PC com filtro opcional e limite seguro."""
    safe_query = (query or "").strip().lower()
    safe_limit = max(1, min(int(limit), 100))
    sort_key = sort_by if sort_by in {"memory", "cpu", "name"} else "memory"

    items: list[dict[str, Any]] = []
    for proc in psutil.process_iter(attrs=["pid", "name", "memory_info", "memory_percent", "cpu_percent", "status"]):
        try:
            info = proc.info
            name = info.get("name") or ""
            if safe_query and safe_query not in name.lower():
                continue
            mem_info = info.get("memory_info")
            mem_mb = round((mem_info.rss / (1024**2)), 1) if mem_info else 0.0
            items.append(
                {
                    "pid": info["pid"],
                    "name": name,
                    "memory_mb": mem_mb,
                    "memory_percent": round(float(info.get("memory_percent") or 0.0), 1),
                    "cpu_percent": round(float(info.get("cpu_percent") or 0.0), 1),
                    "status": info.get("status") or "",
                }
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue

    if sort_key == "memory":
        items.sort(key=lambda x: x["memory_mb"], reverse=True)
    elif sort_key == "cpu":
        items.sort(key=lambda x: x["cpu_percent"], reverse=True)
    else:
        items.sort(key=lambda x: x["name"].lower())

    return {
        "total_matched": len(items),
        "sort_by": sort_key,
        "query": safe_query,
        "processes": items[:safe_limit],
    }
