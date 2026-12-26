from __future__ import annotations

import json
import re
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import httpx

from .downloads import USER_AGENT, download_file_with_progress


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
