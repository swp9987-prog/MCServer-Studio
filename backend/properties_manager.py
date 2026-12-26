from __future__ import annotations

from pathlib import Path
from typing import Any

from .models import PROPERTY_CATEGORIES, PROPERTY_SCHEMA

DEFAULT_PROPERTIES = {
    "motd": "A Minecraft Server - MCServer Studio",
    "server-port": "25565",
    "max-players": "20",
    "difficulty": "easy",
    "gamemode": "survival",
    "force-gamemode": "false",
    "hardcore": "false",
    "level-name": "world",
    "level-seed": "",
    "pvp": "true",
    "spawn-monsters": "true",
    "spawn-animals": "true",
    "spawn-npcs": "true",
    "allow-nether": "true",
    "allow-flight": "false",
    "enable-command-block": "false",
    "view-distance": "10",
    "simulation-distance": "10",
    "online-mode": "true",
    "white-list": "false",
    "enforce-whitelist": "false",
    "spawn-protection": "16",
    "player-idle-timeout": "0",
    "resource-pack": "",
    "require-resource-pack": "false",
}


def _unescape_prop(val: str) -> str:
    return val.replace("\\:", ":").replace("\\=", "=").replace("\\n", "\n")


def _escape_prop(val: str) -> str:
    return val.replace("\r", "").replace("\n", "\\n")


def read_properties(server_dir: Path) -> dict[str, str]:
    prop_file = server_dir / "server.properties"
    result: dict[str, str] = {}
    if not prop_file.exists():
        return dict(DEFAULT_PROPERTIES)
    for line in prop_file.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if "=" in line:
            k, v = line.split("=", 1)
            result[k.strip()] = _unescape_prop(v.strip())
    return result


def read_properties_raw(server_dir: Path) -> str:
    prop_file = server_dir / "server.properties"
    if not prop_file.exists():
        lines = ["# Minecraft server properties (MCServer Studio)"]
        for k, v in DEFAULT_PROPERTIES.items():
            lines.append(f"{k}={v}")
        return "\n".join(lines) + "\n"
    return prop_file.read_text(encoding="utf-8", errors="replace")


def write_properties(server_dir: Path, updates: dict[str, str]) -> dict[str, str]:
    """Update server.properties preserving existing comments and unknown keys."""
    prop_file = server_dir / "server.properties"
    remaining = {k: str(v) for k, v in updates.items()}

    if prop_file.exists():
        existing_lines = prop_file.read_text(encoding="utf-8", errors="replace").splitlines()
    else:
        existing_lines = ["# Minecraft server properties (MCServer Studio)"]
        for k, v in DEFAULT_PROPERTIES.items():
            if k not in remaining:
                existing_lines.append(f"{k}={_escape_prop(v)}")

    new_lines: list[str] = []
    for line in existing_lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in line:
            new_lines.append(line)
            continue
        k, _ = line.split("=", 1)
        key = k.strip()
        if key in remaining:
            new_lines.append(f"{key}={_escape_prop(remaining.pop(key))}")
        else:
            new_lines.append(line)

    for key, val in remaining.items():
        new_lines.append(f"{key}={_escape_prop(val)}")

    prop_file.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    return read_properties(server_dir)


def write_properties_raw(server_dir: Path, content: str) -> dict[str, str]:
    prop_file = server_dir / "server.properties"
    prop_file.write_text(content, encoding="utf-8")
    return read_properties(server_dir)


def get_structured_properties(server_dir: Path) -> dict[str, Any]:
    props = read_properties(server_dir)
    items = []
    known_keys = set()
    for field in PROPERTY_SCHEMA:
        key = field["key"]
        known_keys.add(key)
        val = props.get(key, field.get("default", ""))
        items.append({**field, "value": val})

    extra = {k: v for k, v in props.items() if k not in known_keys}
    return {
        "categories": PROPERTY_CATEGORIES,
        "fields": items,
        "extra": extra,
        "raw": read_properties_raw(server_dir),
    }
