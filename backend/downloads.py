from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any, Callable, Optional

import httpx

USER_AGENT = "MCServerStudio/1.0 (+https://localhost)"

# Simple in-memory TTL cache for version lists
_CACHE: dict[str, tuple[float, Any]] = {}
CACHE_TTL = 300.0  # 5 minutes


def _is_stable_version(ver: str) -> bool:
    lower = ver.lower()
    return not any(tok in lower for tok in ("-rc", "-pre", "-snapshot", "w", "alpha", "beta"))


async def fetch_versions(software: str, include_experimental: bool = False) -> list[dict[str, Any]]:
    """Fetch available Minecraft versions for Paper (Fill v3) or Purpur (v2)."""
    cache_key = f"versions:{software}"
    now = time.time()
    raw_list: list[str]

    if cache_key in _CACHE and now - _CACHE[cache_key][0] < CACHE_TTL:
        raw_list = _CACHE[cache_key][1]
    else:
        async with httpx.AsyncClient(timeout=15.0, headers={"User-Agent": USER_AGENT}) as client:
            if software == "paper":
                resp = await client.get("https://fill.papermc.io/v3/projects/paper")
                resp.raise_for_status()
                data = resp.json()
                versions_map: dict[str, list[str]] = data.get("versions", {})
                raw_list = []
                for group_vers in versions_map.values():
                    for v in group_vers:
                        if v not in raw_list:
                            raw_list.append(v)
            elif software == "purpur":
                resp = await client.get("https://api.purpurmc.org/v2/purpur")
                resp.raise_for_status()
                data = resp.json()
                raw_list = list(reversed(data.get("versions", [])))
            else:
                raise ValueError(f"지원하지 않는 서버 소프트웨어입니다: {software}")
        _CACHE[cache_key] = (now, raw_list)

    result: list[dict[str, Any]] = []
    for v in raw_list:
        stable = _is_stable_version(v)
        if not include_experimental and not stable:
            continue
        result.append({"version": v, "stable": stable})
    return result


async def resolve_download_info(software: str, mc_version: str) -> dict[str, Any]:
    """Resolve latest build number, filename, and download URL for Paper or Purpur."""
    async with httpx.AsyncClient(timeout=20.0, headers={"User-Agent": USER_AGENT}) as client:
        if software == "paper":
            resp = await client.get(f"https://fill.papermc.io/v3/projects/paper/versions/{mc_version}/builds")
            resp.raise_for_status()
            builds = resp.json()
            if not builds:
                raise ValueError(f"Paper {mc_version} 버전에 사용 가능한 빌드가 없습니다.")
            # Prefer STABLE channel if available, else newest build
            chosen = next((b for b in builds if b.get("channel") == "STABLE"), builds[0])
            dl = chosen.get("downloads", {}).get("server:default")
            if not dl or not dl.get("url"):
                raise ValueError("Paper 다운로드 URL을 찾을 수 없습니다.")
            return {
                "software": "paper",
                "mc_version": mc_version,
                "build": str(chosen.get("id")),
                "channel": chosen.get("channel", "UNKNOWN"),
                "filename": dl.get("name", f"paper-{mc_version}.jar"),
                "url": dl["url"],
                "size": dl.get("size", 0),
            }

        elif software == "purpur":
            resp = await client.get(f"https://api.purpurmc.org/v2/purpur/{mc_version}")
            resp.raise_for_status()
            data = resp.json()
            latest = data.get("builds", {}).get("latest")
            if not latest:
                raise ValueError(f"Purpur {mc_version} 버전에 사용 가능한 빌드가 없습니다.")
            return {
                "software": "purpur",
                "mc_version": mc_version,
                "build": str(latest),
                "channel": "STABLE",
                "filename": f"purpur-{mc_version}-{latest}.jar",
                "url": f"https://api.purpurmc.org/v2/purpur/{mc_version}/{latest}/download",
                "size": 0,
            }

        else:
            raise ValueError(f"지원하지 않는 서버 소프트웨어입니다: {software}")


async def download_file_with_progress(
    url: str,
    dest: Path,
    progress_cb: Optional[Callable[[int, int], None]] = None,
) -> int:
    """Download a file asynchronously with streaming progress callbacks."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_dest = dest.with_suffix(dest.suffix + ".part")

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(connect=20.0, read=120.0, write=30.0, pool=20.0),
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT},
    ) as client:
        async with client.stream("GET", url) as resp:
            resp.raise_for_status()
            total = int(resp.headers.get("content-length") or 0)
            downloaded = 0
            with open(tmp_dest, "wb") as f:
                async for chunk in resp.aiter_bytes(chunk_size=65536):
                    if chunk:
                        f.write(chunk)
                        downloaded += len(chunk)
                        if progress_cb:
                            progress_cb(downloaded, total)
                        await asyncio.sleep(0)

    tmp_dest.replace(dest)
    return downloaded
