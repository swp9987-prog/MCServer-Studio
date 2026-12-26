from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import httpx

from .properties_manager import read_properties


def _read_json_list(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _write_json_list(path: Path, data: list[dict[str, Any]]) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


async def lookup_mojang_uuid(username: str) -> tuple[str, str]:
    """Lookup official Mojang UUID; fallback to offline UUID if unavailable."""
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f"https://api.mojang.com/users/profiles/minecraft/{username}")
            if resp.status_code == 200:
                data = resp.json()
                raw_id = data["id"]
                formatted = str(uuid.UUID(raw_id))
                return formatted, data.get("name", username)
    except Exception:
        pass
    # Standard Minecraft offline-mode UUIDv3
    offline_uuid = str(uuid.uuid3(uuid.NAMESPACE_DNS, f"OfflinePlayer:{username}"))
    return offline_uuid, username


def get_players_state(server_dir: Path, online_players: list[dict[str, Any]]) -> dict[str, Any]:
    ops = _read_json_list(server_dir / "ops.json")
    whitelist = _read_json_list(server_dir / "whitelist.json")
    banned = _read_json_list(server_dir / "banned-players.json")
    props = read_properties(server_dir)
    op_names = {entry.get("name", "").lower() for entry in ops}

    enriched_online = [
        {**p, "is_op": p.get("name", "").lower() in op_names}
        for p in online_players
    ]
    return {
        "online": enriched_online,
        "ops": ops,
        "whitelist": whitelist,
        "banned": banned,
        "whitelist_enabled": props.get("white-list", "false").lower() == "true",
    }


async def apply_offline_player_action(
    server_dir: Path,
    username: str,
    action: str,
    reason: str = "",
) -> dict[str, Any]:
    """Modify ops.json, whitelist.json, or banned-players.json directly when server is stopped."""
    uname_lower = username.lower()

    if action == "op":
        path = server_dir / "ops.json"
        entries = _read_json_list(path)
        if not any(e.get("name", "").lower() == uname_lower for e in entries):
            uid, proper = await lookup_mojang_uuid(username)
            entries.append({"uuid": uid, "name": proper, "level": 4, "bypassesPlayerLimit": False})
            _write_json_list(path, entries)
        return {"message": f"{username}님을 관리자(OP)로 추가했습니다."}

    if action == "deop":
        path = server_dir / "ops.json"
        entries = [e for e in _read_json_list(path) if e.get("name", "").lower() != uname_lower]
        _write_json_list(path, entries)
        return {"message": f"{username}님의 관리자(OP) 권한을 해제했습니다."}

    if action == "whitelist_add":
        path = server_dir / "whitelist.json"
        entries = _read_json_list(path)
        if not any(e.get("name", "").lower() == uname_lower for e in entries):
            uid, proper = await lookup_mojang_uuid(username)
            entries.append({"uuid": uid, "name": proper})
            _write_json_list(path, entries)
        return {"message": f"{username}님을 화이트리스트에 추가했습니다."}

    if action == "whitelist_remove":
        path = server_dir / "whitelist.json"
        entries = [e for e in _read_json_list(path) if e.get("name", "").lower() != uname_lower]
        _write_json_list(path, entries)
        return {"message": f"{username}님을 화이트리스트에서 제거했습니다."}

    if action == "ban":
        path = server_dir / "banned-players.json"
        entries = _read_json_list(path)
        if not any(e.get("name", "").lower() == uname_lower for e in entries):
            uid, proper = await lookup_mojang_uuid(username)
            now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S +0000")
            entries.append({
                "uuid": uid,
                "name": proper,
                "created": now_str,
                "source": "MCServer Studio",
                "expires": "forever",
                "reason": reason or "Banned by an operator.",
            })
            _write_json_list(path, entries)
        return {"message": f"{username}님을 차단 목록에 추가했습니다."}

    if action == "pardon":
        path = server_dir / "banned-players.json"
        entries = [e for e in _read_json_list(path) if e.get("name", "").lower() != uname_lower]
        _write_json_list(path, entries)
        return {"message": f"{username}님의 차단을 해제했습니다."}

    return {"message": "서버가 실행 중일 때만 사용할 수 있는 작업입니다.", "requires_running": True}


def build_console_command(
    username: str,
    action: str,
    reason: str = "",
    gamemode: Optional[str] = None,
) -> Optional[str]:
    clean_user = username.strip()
    clean_reason = (reason or "").strip()
    if action == "op":
        return f"op {clean_user}"
    if action == "deop":
        return f"deop {clean_user}"
    if action == "whitelist_add":
        return f"whitelist add {clean_user}"
    if action == "whitelist_remove":
        return f"whitelist remove {clean_user}"
    if action == "kick":
        return f"kick {clean_user} {clean_reason}".strip()
    if action == "ban":
        return f"ban {clean_user} {clean_reason}".strip()
    if action == "pardon":
        return f"pardon {clean_user}"
    if action == "gamemode" and gamemode:
        return f"gamemode {gamemode} {clean_user}"
    return None
