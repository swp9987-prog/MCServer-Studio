from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import httpx

from .downloads import USER_AGENT, download_file_with_progress

MINEKUBE_PROJECT_ID = "PuSyuNRf"
_MODRINTH_LATEST_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_CACHE_TTL = 300.0


def _normalize_ver(ver: str) -> str:
    """Normalize version strings like 'v0.16.1+spigot' -> '0.16.1' for comparison."""
    v = (ver or "").strip().lower()
    if "+" in v:
        v = v.split("+", 1)[0]
    if v.startswith("v"):
        v = v[1:]
    return v.strip()


def _sha512_file(path: Path) -> str:
    h = hashlib.sha512()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


async def fetch_modrinth_latest_version(project_id: str, force: bool = False) -> dict[str, Any]:
    """Fetch latest Paper/Spigot compatible release info for a Modrinth project."""
    now = time.time()
    if not force and project_id in _MODRINTH_LATEST_CACHE:
        ts, cached = _MODRINTH_LATEST_CACHE[project_id]
        if now - ts < _CACHE_TTL:
            return cached

    loaders = json.dumps(["paper", "purpur", "spigot", "bukkit"])
    async with httpx.AsyncClient(timeout=12.0, headers={"User-Agent": USER_AGENT}) as client:
        resp = await client.get(
            f"https://api.modrinth.com/v2/project/{project_id}/version",
            params={"loaders": loaders},
        )
        resp.raise_for_status()
        versions = resp.json()

    if not versions:
        return {}
    latest = versions[0]
    files = latest.get("files") or []
    primary = next((f for f in files if f.get("primary")), files[0] if files else {})
    info = {
        "project_id": project_id,
        "version_id": latest.get("id", ""),
        "version_number": latest.get("version_number", ""),
        "normalized_version": _normalize_ver(latest.get("version_number", "")),
        "date_published": (latest.get("date_published") or "")[:10],
        "game_versions": latest.get("game_versions") or [],
        "filename": primary.get("filename", ""),
    }
    _MODRINTH_LATEST_CACHE[project_id] = (now, info)
    return info


def _safe_filename(name: str) -> str:
    cleaned = Path(name).name
    cleaned = re.sub(r'[<>:"/\\|?*]', "_", cleaned)
    return cleaned


def _inspect_plugin_jar(jar_path: Path) -> dict[str, str]:
    """Best-effort extract plugin name/version/description from plugin.yml or paper-plugin.yml."""
    meta = {"name": "", "version": "", "description": ""}
    try:
        with zipfile.ZipFile(jar_path, "r") as zf:
            for yml_name in ("paper-plugin.yml", "plugin.yml"):
                if yml_name in zf.namelist():
                    text = zf.read(yml_name).decode("utf-8", errors="replace")
                    for line in text.splitlines():
                        if not line.startswith(" ") and ":" in line:
                            k, v = line.split(":", 1)
                            k = k.strip().lower()
                            v = v.strip().strip("'\"")
                            if k in ("name", "version", "description") and not meta[k]:
                                meta[k] = v
                    break
    except Exception:
        pass
    return meta


def list_plugins(server_dir: Path) -> list[dict[str, Any]]:
    plugins_dir = server_dir / "plugins"
    plugins_dir.mkdir(parents=True, exist_ok=True)
    items: list[dict[str, Any]] = []

    for entry in sorted(plugins_dir.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_file():
            continue
        name = entry.name
        if name.endswith(".jar"):
            enabled = True
            base_name = name
        elif name.endswith(".jar.disabled"):
            enabled = False
            base_name = name[: -len(".disabled")]
        else:
            continue

        stat = entry.stat()
        meta = _inspect_plugin_jar(entry)
        items.append({
            "filename": name,
            "display_name": meta["name"] or base_name[:-4],
            "version": meta["version"],
            "description": meta["description"],
            "enabled": enabled,
            "size": stat.st_size,
            "modified_at": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
        })

    return items


def toggle_plugin(server_dir: Path, filename: str) -> dict[str, Any]:
    plugins_dir = server_dir / "plugins"
    target = (plugins_dir / Path(filename).name).resolve()
    if target.parent != plugins_dir.resolve() or not target.exists():
        raise FileNotFoundError("플러그인 파일을 찾을 수 없습니다.")

    if target.name.endswith(".jar"):
        new_path = target.with_name(target.name + ".disabled")
        enabled = False
    elif target.name.endswith(".jar.disabled"):
        new_path = target.with_name(target.name[: -len(".disabled")])
        enabled = True
    else:
        raise ValueError("지원하지 않는 파일 형식입니다.")

    target.rename(new_path)
    return {"filename": new_path.name, "enabled": enabled}


def delete_plugin(server_dir: Path, filename: str) -> None:
    plugins_dir = server_dir / "plugins"
    target = (plugins_dir / Path(filename).name).resolve()
    if target.parent != plugins_dir.resolve() or not target.exists():
        raise FileNotFoundError("플러그인 파일을 찾을 수 없습니다.")
    target.unlink()


def save_uploaded_plugin(server_dir: Path, filename: str, content: bytes) -> dict[str, Any]:
    safe = _safe_filename(filename)
    if not safe.lower().endswith(".jar"):
        raise ValueError(".jar 플러그인 파일만 업로드할 수 있습니다.")
    plugins_dir = server_dir / "plugins"
    plugins_dir.mkdir(parents=True, exist_ok=True)
    dest = plugins_dir / safe
    dest.write_bytes(content)
    return {"filename": safe, "size": len(content)}


async def search_modrinth_plugins(
    query: str = "",
    mc_version: Optional[str] = None,
    software: str = "paper",
    category: Optional[str] = None,
    limit: int = 24,
    offset: int = 0,
    sort: str = "downloads",
) -> dict[str, Any]:
    """Search Paper/Purpur compatible plugins on Modrinth v2 API with pagination & category filtering."""
    facets: list[list[str]] = [
        ["categories:paper", "categories:purpur", "categories:spigot", "categories:bukkit"],
    ]
    clean_cat = (category or "").strip().lower()
    if clean_cat and clean_cat != "all":
        facets.append([f"categories:{clean_cat}"])
    if mc_version:
        facets.append([f"versions:{mc_version}"])

    params: dict[str, Any] = {
        "query": query.strip(),
        "facets": json.dumps(facets),
        "limit": limit,
        "offset": offset,
        "index": sort if sort in ("relevance", "downloads", "follows", "newest", "updated") else "downloads",
    }

    async with httpx.AsyncClient(timeout=15.0, headers={"User-Agent": USER_AGENT}) as client:
        resp = await client.get("https://api.modrinth.com/v2/search", params=params)
        resp.raise_for_status()
        data = resp.json()

        # If filtering by exact mc_version gave 0 results on page 1, retry without version facet
        fallback_used = False
        if mc_version and offset == 0 and not data.get("hits"):
            facets_no_ver = [
                ["categories:paper", "categories:purpur", "categories:spigot", "categories:bukkit"],
            ]
            if clean_cat and clean_cat != "all":
                facets_no_ver.append([f"categories:{clean_cat}"])
            params["facets"] = json.dumps(facets_no_ver)
            resp = await client.get("https://api.modrinth.com/v2/search", params=params)
            resp.raise_for_status()
            data = resp.json()
            fallback_used = True

    hits = []
    for h in data.get("hits", []):
        vers = h.get("versions", []) or []
        hits.append({
            "project_id": h.get("project_id"),
            "slug": h.get("slug"),
            "title": h.get("title"),
            "description": h.get("description", ""),
            "author": h.get("author", ""),
            "downloads": h.get("downloads", 0),
            "follows": h.get("follows", 0),
            "icon_url": h.get("icon_url") or "",
            "categories": h.get("display_categories") or h.get("categories") or [],
            "versions": vers,
            "exact_compat": bool(mc_version and mc_version in vers),
            "url": f"https://modrinth.com/plugin/{h.get('slug')}",
        })

    total_hits = int(data.get("total_hits", len(hits)))
    return {
        "hits": hits,
        "total_hits": total_hits,
        "offset": offset,
        "limit": limit,
        "has_more": (offset + len(hits)) < total_hits,
        "fallback_all_versions": fallback_used,
    }


async def install_modrinth_plugin(
    server_dir: Path,
    project_id: str,
    mc_version: Optional[str] = None,
    software: str = "paper",
    version_id: Optional[str] = None,
) -> dict[str, Any]:
    """Download the best compatible plugin .jar from Modrinth into plugins/."""
    loaders = json.dumps(["paper", "purpur", "spigot", "bukkit"])
    async with httpx.AsyncClient(timeout=20.0, headers={"User-Agent": USER_AGENT}) as client:
        if version_id:
            resp = await client.get(f"https://api.modrinth.com/v2/version/{version_id}")
            resp.raise_for_status()
            chosen = resp.json()
        else:
            resp = await client.get(
                f"https://api.modrinth.com/v2/project/{project_id}/version",
                params={"loaders": loaders},
            )
            resp.raise_for_status()
            versions = resp.json()
            if not versions:
                raise ValueError("Paper/Purpur 호환 버전을 찾을 수 없습니다.")

            chosen = None
            if mc_version:
                # Exact match first
                for v in versions:
                    if mc_version in (v.get("game_versions") or []):
                        chosen = v
                        break
                # Major.minor prefix fallback (e.g. 1.21.4 -> 1.21)
                if not chosen:
                    prefix = ".".join(mc_version.split(".")[:2])
                    for v in versions:
                        if any(gv.startswith(prefix) for gv in (v.get("game_versions") or [])):
                            chosen = v
                            break
            if not chosen:
                chosen = versions[0]

    files = chosen.get("files") or []
    primary = next((f for f in files if f.get("primary")), files[0] if files else None)
    if not primary or not primary.get("url"):
        raise ValueError("다운로드 가능한 .jar 파일을 찾을 수 없습니다.")

    filename = _safe_filename(primary.get("filename", f"{project_id}.jar"))
    dest = server_dir / "plugins" / filename
    size = await download_file_with_progress(primary["url"], dest)

    exact_compat = bool(mc_version and mc_version in (chosen.get("game_versions") or []))
    return {
        "filename": filename,
        "version_number": chosen.get("version_number", ""),
        "game_versions": chosen.get("game_versions", []),
        "exact_compat": exact_compat,
        "size": size,
    }


async def check_plugins_updates(
    server_dir: Path,
    mc_version: Optional[str] = None,
    force: bool = False,
) -> dict[str, Any]:
    """Batch-check Modrinth updates for all installed plugins (including patched connect-spigot.jar)."""
    plugins_dir = server_dir / "plugins"
    plugins_dir.mkdir(parents=True, exist_ok=True)

    jar_files: list[Path] = []
    for entry in sorted(plugins_dir.iterdir(), key=lambda p: p.name.lower()):
        if entry.is_file() and (entry.name.endswith(".jar") or entry.name.endswith(".jar.disabled")):
            jar_files.append(entry)

    if not jar_files:
        return {"checked_count": 0, "updates_available": 0, "items": {}}

    # Hash files off the event loop
    hash_to_file: dict[str, Path] = {}
    meta_by_name: dict[str, dict[str, str]] = {}
    for jf in jar_files:
        h = await asyncio.to_thread(_sha512_file, jf)
        hash_to_file[h] = jf
        meta_by_name[jf.name] = _inspect_plugin_jar(jf)

    loaders = ["paper", "purpur", "spigot", "bukkit"]
    matched: dict[str, dict[str, Any]] = {}

    async with httpx.AsyncClient(timeout=15.0, headers={"User-Agent": USER_AGENT}) as client:
        all_hashes = list(hash_to_file.keys())
        # Pass 1: try matching with server's exact MC version
        if mc_version:
            try:
                resp = await client.post(
                    "https://api.modrinth.com/v2/version_files/update",
                    json={
                        "hashes": all_hashes,
                        "algorithm": "sha512",
                        "loaders": loaders,
                        "game_versions": [mc_version],
                    },
                )
                if resp.status_code == 200:
                    matched.update(resp.json())
            except Exception:
                pass

        # Pass 2: fallback without game_versions filter for unmatched hashes
        remaining = [h for h in all_hashes if h not in matched]
        if remaining:
            try:
                resp = await client.post(
                    "https://api.modrinth.com/v2/version_files/update",
                    json={
                        "hashes": remaining,
                        "algorithm": "sha512",
                        "loaders": loaders,
                        "game_versions": [],
                    },
                )
                if resp.status_code == 200:
                    matched.update(resp.json())
            except Exception:
                pass

    items: dict[str, dict[str, Any]] = {}
    updates_count = 0

    for h, jf in hash_to_file.items():
        fname = jf.name
        meta = meta_by_name.get(fname, {})
        cur_ver = meta.get("version", "")

        # Special handling for Minekube Connect (supports locally patched connect-spigot.jar)
        if fname.lower().startswith("connect-") and meta.get("name", "").lower() == "connect":
            try:
                latest_mk = await fetch_modrinth_latest_version(MINEKUBE_PROJECT_ID, force=force)
                latest_num = latest_mk.get("version_number", "")
                is_update = bool(
                    cur_ver
                    and latest_num
                    and _normalize_ver(cur_ver) != _normalize_ver(latest_num)
                )
                if is_update:
                    updates_count += 1
                items[fname] = {
                    "source": "modrinth",
                    "project_id": MINEKUBE_PROJECT_ID,
                    "current_version": cur_ver,
                    "latest_version": latest_num,
                    "latest_version_id": latest_mk.get("version_id", ""),
                    "latest_filename": latest_mk.get("filename", fname),
                    "date_published": latest_mk.get("date_published", ""),
                    "update_available": is_update,
                }
                continue
            except Exception:
                pass

        ver_obj = matched.get(h)
        if not ver_obj:
            items[fname] = {
                "source": "unknown",
                "current_version": cur_ver,
                "update_available": False,
            }
            continue

        files = ver_obj.get("files") or []
        primary = next((f for f in files if f.get("primary")), files[0] if files else {})
        latest_hash = (primary.get("hashes") or {}).get("sha512", "")
        latest_num = ver_obj.get("version_number", "")
        is_update = bool(latest_hash and latest_hash != h)
        if is_update:
            updates_count += 1

        items[fname] = {
            "source": "modrinth",
            "project_id": ver_obj.get("project_id", ""),
            "current_version": cur_ver,
            "latest_version": latest_num,
            "latest_version_id": ver_obj.get("id", ""),
            "latest_filename": primary.get("filename", fname),
            "date_published": (ver_obj.get("date_published") or "")[:10],
            "update_available": is_update,
        }

    return {
        "checked_count": len(jar_files),
        "updates_available": updates_count,
        "items": items,
    }
