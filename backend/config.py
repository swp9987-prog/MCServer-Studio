from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

import psutil


def get_base_dir() -> Path:
    """Return project root (or PyInstaller executable dir when frozen)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_resource_dir() -> Path:
    """Return resource directory for frontend files (supports PyInstaller _MEIPASS)."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent


BASE_DIR = get_base_dir()
RESOURCE_DIR = get_resource_dir()
FRONTEND_DIR = RESOURCE_DIR / "frontend"

DATA_DIR = BASE_DIR / "data"
SERVERS_DIR = DATA_DIR / "servers"
BACKUPS_DIR = DATA_DIR / "backups"
REGISTRY_FILE = DATA_DIR / "servers.json"

DATA_DIR.mkdir(parents=True, exist_ok=True)
SERVERS_DIR.mkdir(parents=True, exist_ok=True)
BACKUPS_DIR.mkdir(parents=True, exist_ok=True)


def detect_java() -> dict[str, Any]:
    """Find system Java executable and parse its version."""
    candidates: list[str] = []
    which_java = shutil.which("java")
    if which_java:
        candidates.append(which_java)

    java_home = os.environ.get("JAVA_HOME")
    if java_home:
        exe = Path(java_home) / "bin" / ("java.exe" if os.name == "nt" else "java")
        if exe.exists() and str(exe) not in candidates:
            candidates.append(str(exe))

    for java_path in candidates:
        try:
            proc = subprocess.run(
                [java_path, "-version"],
                capture_output=True,
                text=True,
                timeout=5,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            output = (proc.stderr or "") + "\n" + (proc.stdout or "")
            ver_match = re.search(r'version\s+"([^"]+)"', output)
            version_str = ver_match.group(1) if ver_match else "unknown"
            major = 0
            if version_str != "unknown":
                parts = version_str.split(".")
                major = int(parts[1]) if parts[0] == "1" and len(parts) > 1 else int(re.sub(r"\D.*", "", parts[0]) or 0)
            return {
                "installed": True,
                "path": java_path,
                "version": version_str,
                "major": major,
                "raw": output.strip().splitlines()[0] if output.strip() else "",
            }
        except Exception:
            continue

    return {
        "installed": False,
        "path": "",
        "version": "",
        "major": 0,
        "raw": "Java를 찾을 수 없습니다.",
    }


def get_local_ip() -> str:
    """Get primary LAN IPv4 address for easy sharing."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def get_system_info() -> dict[str, Any]:
    """Return system RAM, CPU cores, Java info, and local IP."""
    vm = psutil.virtual_memory()
    total_ram_mb = int(vm.total / (1024 * 1024))
    available_ram_mb = int(vm.available / (1024 * 1024))
    max_recommended_mb = max(1024, min(total_ram_mb - 2048, int(total_ram_mb * 0.75)))
    # Round to nearest 512MB
    max_recommended_mb = max(1024, (max_recommended_mb // 512) * 512)
    return {
        "cpu_count": psutil.cpu_count(logical=True) or 4,
        "total_ram_mb": total_ram_mb,
        "available_ram_mb": available_ram_mb,
        "max_recommended_ram_mb": max_recommended_mb,
        "local_ip": get_local_ip(),
        "java": detect_java(),
        "data_dir": str(DATA_DIR),
    }


def load_registry() -> dict[str, Any]:
    if not REGISTRY_FILE.exists():
        return {"servers": {}}
    try:
        return json.loads(REGISTRY_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {"servers": {}}


def save_registry(data: dict[str, Any]) -> None:
    REGISTRY_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = REGISTRY_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(REGISTRY_FILE)
