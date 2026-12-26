from __future__ import annotations

import asyncio
import json
import shutil
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import BACKUPS_DIR
from .properties_manager import read_properties


def _server_backup_dir(server_id: str) -> Path:
    d = BACKUPS_DIR / server_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def _meta_file(server_id: str) -> Path:
    return _server_backup_dir(server_id) / "metadata.json"


def _load_meta(server_id: str) -> dict[str, Any]:
    mf = _meta_file(server_id)
    if not mf.exists():
        return {}
    try:
        return json.loads(mf.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_meta(server_id: str, meta: dict[str, Any]) -> None:
    _meta_file(server_id).write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")


def _detect_world_dirs(server_dir: Path) -> list[Path]:
    props = read_properties(server_dir)
    level_name = props.get("level-name", "world").strip() or "world"
    candidates = [
        server_dir / level_name,
        server_dir / f"{level_name}_nether",
        server_dir / f"{level_name}_the_end",
    ]
    found = [p for p in candidates if p.exists() and p.is_dir()]
    if not found:
        # Also include any directory containing level.dat
        for child in server_dir.iterdir():
            if child.is_dir() and (child / "level.dat").exists():
                found.append(child)
    return found


def list_backups(server_id: str) -> list[dict[str, Any]]:
    bdir = _server_backup_dir(server_id)
    meta = _load_meta(server_id)
    items: list[dict[str, Any]] = []
    for z in sorted(bdir.glob("*.zip"), key=lambda p: p.stat().st_mtime, reverse=True):
        stat = z.stat()
        info = meta.get(z.name, {})
        items.append({
            "id": z.name,
            "filename": z.name,
            "note": info.get("note", ""),
            "worlds": info.get("worlds", []),
            "size": stat.st_size,
            "created_at": info.get(
                "created_at",
                datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
            ),
            "auto": bool(info.get("auto", False)),
        })
    return items


def _create_backup_sync(server_id: str, server_dir: Path, note: str, auto: bool = False) -> dict[str, Any]:
    worlds = _detect_world_dirs(server_dir)
    if not worlds:
        raise ValueError("백업할 월드 폴더가 아직 없습니다. 서버를 한 번 이상 실행해 월드를 생성해 주세요.")

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"backup_{ts}.zip"
    bdir = _server_backup_dir(server_id)
    dest = bdir / filename

    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for wdir in worlds:
            for file_path in wdir.rglob("*"):
                if not file_path.is_file():
                    continue
                if file_path.name == "session.lock":
                    continue
                arcname = file_path.relative_to(server_dir)
                try:
                    zf.write(file_path, arcname)
                except PermissionError:
                    # Skip locked transient files during live backup
                    continue

    created_at = datetime.now().isoformat(timespec="seconds")
    meta = _load_meta(server_id)
    meta[filename] = {
        "note": note.strip() or ("자동 백업" if auto else "수동 백업"),
        "worlds": [w.name for w in worlds],
        "created_at": created_at,
        "auto": auto,
    }
    _save_meta(server_id, meta)

    return {
        "id": filename,
        "filename": filename,
        "note": meta[filename]["note"],
        "worlds": meta[filename]["worlds"],
        "size": dest.stat().st_size,
        "created_at": created_at,
        "auto": auto,
    }


async def create_backup(server_id: str, server_dir: Path, note: str = "", auto: bool = False) -> dict[str, Any]:
    return await asyncio.to_thread(_create_backup_sync, server_id, server_dir, note, auto)


def _restore_backup_sync(server_id: str, server_dir: Path, backup_id: str) -> dict[str, Any]:
    bdir = _server_backup_dir(server_id)
    target = (bdir / Path(backup_id).name).resolve()
    if target.parent != bdir.resolve() or not target.exists():
        raise FileNotFoundError("백업 파일을 찾을 수 없습니다.")

    with zipfile.ZipFile(target, "r") as zf:
        # Determine top-level world directories in the archive
        top_dirs: set[str] = set()
        for member in zf.namelist():
            parts = Path(member).parts
            if not parts or ".." in parts or Path(member).is_absolute():
                raise ValueError("잘못된 백업 아카이브 경로입니다.")
            top_dirs.add(parts[0])

        # Remove existing target world folders cleanly before extracting
        for dname in top_dirs:
            existing = server_dir / dname
            if existing.exists() and existing.is_dir():
                shutil.rmtree(existing)

        zf.extractall(server_dir)

    return {"restored": backup_id, "worlds": sorted(top_dirs)}


async def restore_backup(server_id: str, server_dir: Path, backup_id: str) -> dict[str, Any]:
    return await asyncio.to_thread(_restore_backup_sync, server_id, server_dir, backup_id)


def delete_backup(server_id: str, backup_id: str) -> None:
    bdir = _server_backup_dir(server_id)
    target = (bdir / Path(backup_id).name).resolve()
    if target.parent != bdir.resolve() or not target.exists():
        raise FileNotFoundError("백업 파일을 찾을 수 없습니다.")
    target.unlink()
    meta = _load_meta(server_id)
    if target.name in meta:
        del meta[target.name]
        _save_meta(server_id, meta)


def get_backup_path(server_id: str, backup_id: str) -> Path:
    bdir = _server_backup_dir(server_id)
    target = (bdir / Path(backup_id).name).resolve()
    if target.parent != bdir.resolve() or not target.exists():
        raise FileNotFoundError("백업 파일을 찾을 수 없습니다.")
    return target
