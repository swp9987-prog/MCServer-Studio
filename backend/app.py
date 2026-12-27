from __future__ import annotations

import asyncio
import os
import re
import subprocess
import webbrowser
from contextlib import asynccontextmanager
from typing import Any, Optional

from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .backup_manager import create_backup, delete_backup, get_backup_path, list_backups, restore_backup
from .config import FRONTEND_DIR, get_system_info
from .downloads import fetch_versions
from .models import (
    BackupCreateRequest,
    ChangeVersionRequest,
    CommandRequest,
    CreateServerRequest,
    ModrinthInstallRequest,
    PlayerActionRequest,
    PropertiesRawRequest,
    PropertiesUpdateRequest,
    UpdateServerConfigRequest,
)
from .network_manager import (
    add_windows_firewall_rule,
    cleanup_upnp_mappings,
    get_minekube_state,
    get_minekube_state_with_update,
    get_network_diagnostics,
    get_security_checklist,
    install_minekube_plugin,
    remove_minekube_plugin,
    remove_windows_firewall_rule,
    set_minekube_endpoint,
    upnp_add_port_mapping,
    upnp_remove_port_mapping,
    validate_port,
)
from .player_manager import apply_offline_player_action, build_console_command, get_players_state
from .plugin_manager import (
    MINEKUBE_PROJECT_ID,
    check_plugins_updates,
    delete_plugin,
    install_modrinth_plugin,
    list_plugins,
    save_uploaded_plugin,
    search_modrinth_plugins,
    toggle_plugin,
)
from .properties_manager import get_structured_properties, write_properties, write_properties_raw
from .server_manager import ServerManager

manager = ServerManager()


@asynccontextmanager
async def lifespan(app: FastAPI):
    manager.start_background_tasks()
    yield
    await cleanup_upnp_mappings()
    await manager.shutdown_all()


LOCAL_ORIGIN_RE = re.compile(r"^https?://(127\.0\.0\.1|localhost)(:\d+)?$", re.I)

app = FastAPI(title="MCServer Studio", version="1.0.5", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^https?://(127\.0\.0\.1|localhost)(:\d+)?$",
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type"],
)


@app.middleware("http")
async def block_cross_site_local_requests(request: Request, call_next):
    """Block browser requests from external websites to the local management API."""
    origin = request.headers.get("origin")
    if origin and not LOCAL_ORIGIN_RE.match(origin):
        return JSONResponse(
            status_code=403,
            content={"detail": "외부 웹사이트에서의 로컬 구동기 API 접근이 차단되었습니다."},
        )
    return await call_next(request)


def _handle_err(exc: Exception) -> HTTPException:
    if isinstance(exc, KeyError):
        return HTTPException(status_code=404, detail=str(exc).strip("'\""))
    if isinstance(exc, FileNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, (ValueError, RuntimeError)):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=500, detail=str(exc))


# ---------------------------------------------------------------------------
# System & Downloads
# ---------------------------------------------------------------------------

@app.get("/api/system/info")
async def api_system_info() -> dict[str, Any]:
    return get_system_info()


@app.post("/api/system/open-url")
async def api_open_url(payload: dict[str, str]) -> dict[str, Any]:
    url = (payload.get("url") or "").strip()
    if not url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="유효한 http/https URL이 아닙니다.")
    webbrowser.open(url)
    return {"ok": True}


@app.get("/api/downloads/{software}/versions")
async def api_software_versions(
    software: str,
    include_experimental: bool = Query(default=False),
) -> dict[str, Any]:
    try:
        versions = await fetch_versions(software, include_experimental=include_experimental)
        return {"software": software, "versions": versions}
    except Exception as exc:
        raise _handle_err(exc)


# ---------------------------------------------------------------------------
# Server CRUD & Lifecycle
# ---------------------------------------------------------------------------

@app.get("/api/servers")
async def api_list_servers() -> dict[str, Any]:
    return {"servers": manager.list_servers()}


@app.post("/api/servers")
async def api_create_server(req: CreateServerRequest) -> dict[str, Any]:
    try:
        return manager.start_create_server_task(req)
    except Exception as exc:
        raise _handle_err(exc)


@app.get("/api/tasks/{task_id}")
async def api_get_task(task_id: str) -> dict[str, Any]:
    try:
        return manager.get_creation_task(task_id)
    except Exception as exc:
        raise _handle_err(exc)


@app.get("/api/servers/{server_id}")
async def api_get_server(server_id: str) -> dict[str, Any]:
    try:
        return manager.get_server(server_id)
    except Exception as exc:
        raise _handle_err(exc)


@app.patch("/api/servers/{server_id}/config")
async def api_update_server_config(server_id: str, req: UpdateServerConfigRequest) -> dict[str, Any]:
    try:
        return manager.update_server_config(server_id, req)
    except Exception as exc:
        raise _handle_err(exc)


@app.post("/api/servers/{server_id}/change-version")
async def api_change_server_version(server_id: str, req: ChangeVersionRequest) -> dict[str, Any]:
    try:
        return manager.start_change_version_task(server_id, req)
    except Exception as exc:
        raise _handle_err(exc)


@app.delete("/api/servers/{server_id}")
async def api_delete_server(server_id: str) -> dict[str, Any]:
    try:
        await manager.delete_server(server_id)
        return {"ok": True}
    except Exception as exc:
        raise _handle_err(exc)


@app.post("/api/servers/{server_id}/start")
async def api_start_server(server_id: str) -> dict[str, Any]:
    try:
        return await manager.start_server(server_id)
    except Exception as exc:
        raise _handle_err(exc)


@app.post("/api/servers/{server_id}/stop")
async def api_stop_server(server_id: str) -> dict[str, Any]:
    try:
        return await manager.stop_server(server_id)
    except Exception as exc:
        raise _handle_err(exc)


@app.post("/api/servers/{server_id}/restart")
async def api_restart_server(server_id: str) -> dict[str, Any]:
    try:
        return await manager.restart_server(server_id)
    except Exception as exc:
        raise _handle_err(exc)


@app.post("/api/servers/{server_id}/kill")
async def api_kill_server(server_id: str) -> dict[str, Any]:
    try:
        return await manager.kill_server(server_id)
    except Exception as exc:
        raise _handle_err(exc)


@app.post("/api/servers/{server_id}/command")
async def api_send_command(server_id: str, req: CommandRequest) -> dict[str, Any]:
    try:
        await manager.send_command(server_id, req.command)
        return {"ok": True}
    except Exception as exc:
        raise _handle_err(exc)


@app.get("/api/servers/{server_id}/logs")
async def api_get_logs(server_id: str) -> dict[str, Any]:
    try:
        manager.get_server_record(server_id)
        return {"logs": manager.get_logs(server_id)}
    except Exception as exc:
        raise _handle_err(exc)


@app.post("/api/servers/{server_id}/open-folder")
async def api_open_folder(server_id: str) -> dict[str, Any]:
    try:
        sdir = manager.get_server_dir(server_id)
        if os.name == "nt":
            os.startfile(str(sdir))  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", str(sdir)])
        return {"ok": True, "path": str(sdir)}
    except Exception as exc:
        raise _handle_err(exc)


# ---------------------------------------------------------------------------
# server.properties GUI Editor
# ---------------------------------------------------------------------------

@app.get("/api/servers/{server_id}/properties")
async def api_get_properties(server_id: str) -> dict[str, Any]:
    try:
        sdir = manager.get_server_dir(server_id)
        return get_structured_properties(sdir)
    except Exception as exc:
        raise _handle_err(exc)


@app.put("/api/servers/{server_id}/properties")
async def api_update_properties(server_id: str, req: PropertiesUpdateRequest) -> dict[str, Any]:
    try:
        sdir = manager.get_server_dir(server_id)
        write_properties(sdir, req.properties)
        # Keep port synced in registry if changed
        if "server-port" in req.properties:
            try:
                rec = manager.get_server_record(server_id)
                rec["port"] = int(req.properties["server-port"])
                manager._save()
            except Exception:
                pass
        return get_structured_properties(sdir)
    except Exception as exc:
        raise _handle_err(exc)


@app.put("/api/servers/{server_id}/properties/raw")
async def api_update_properties_raw(server_id: str, req: PropertiesRawRequest) -> dict[str, Any]:
    try:
        sdir = manager.get_server_dir(server_id)
        write_properties_raw(sdir, req.content)
        return get_structured_properties(sdir)
    except Exception as exc:
        raise _handle_err(exc)


# ---------------------------------------------------------------------------
# Player Management
# ---------------------------------------------------------------------------

@app.get("/api/servers/{server_id}/players")
async def api_get_players(server_id: str) -> dict[str, Any]:
    try:
        sdir = manager.get_server_dir(server_id)
        rt = manager.get_runtime(server_id)
        return get_players_state(sdir, list(rt.online_players.values()))
    except Exception as exc:
        raise _handle_err(exc)


@app.post("/api/servers/{server_id}/players/action")
async def api_player_action(server_id: str, req: PlayerActionRequest) -> dict[str, Any]:
    try:
        sdir = manager.get_server_dir(server_id)
        rt = manager.get_runtime(server_id)
        if rt.status in ("starting", "running"):
            cmd = build_console_command(req.username, req.action, req.reason or "", req.gamemode)
            if not cmd:
                raise ValueError("지원하지 않는 플레이어 명령입니다.")
            await manager.send_command(server_id, cmd)
            await asyncio.sleep(0.35)
            return {
                "ok": True,
                "mode": "live",
                "command": cmd,
                "message": f"실행 중인 서버에 명령을 전송했습니다: /{cmd}",
                "players": get_players_state(sdir, list(rt.online_players.values())),
            }
        else:
            res = await apply_offline_player_action(sdir, req.username, req.action, req.reason or "")
            if res.get("requires_running"):
                raise RuntimeError(res["message"])
            return {
                "ok": True,
                "mode": "offline",
                "message": res["message"],
                "players": get_players_state(sdir, []),
            }
    except Exception as exc:
        raise _handle_err(exc)


@app.post("/api/servers/{server_id}/players/whitelist-toggle")
async def api_toggle_whitelist(server_id: str, payload: dict[str, bool]) -> dict[str, Any]:
    try:
        enabled = bool(payload.get("enabled", False))
        sdir = manager.get_server_dir(server_id)
        write_properties(sdir, {"white-list": "true" if enabled else "false"})
        rt = manager.get_runtime(server_id)
        if rt.status == "running":
            await manager.send_command(server_id, "whitelist on" if enabled else "whitelist off")
        return {"ok": True, "whitelist_enabled": enabled}
    except Exception as exc:
        raise _handle_err(exc)


# ---------------------------------------------------------------------------
# Plugin Management & Modrinth
# ---------------------------------------------------------------------------

@app.get("/api/servers/{server_id}/plugins")
async def api_list_plugins(server_id: str) -> dict[str, Any]:
    try:
        sdir = manager.get_server_dir(server_id)
        return {"plugins": list_plugins(sdir)}
    except Exception as exc:
        raise _handle_err(exc)


@app.get("/api/servers/{server_id}/plugins/check-updates")
async def api_check_plugins_updates(
    server_id: str,
    force: bool = Query(default=False),
) -> dict[str, Any]:
    try:
        rec = manager.get_server_record(server_id)
        sdir = manager.get_server_dir(server_id)
        return await check_plugins_updates(sdir, mc_version=rec.get("mc_version"), force=force)
    except Exception as exc:
        raise _handle_err(exc)


@app.post("/api/servers/{server_id}/plugins/update")
async def api_update_plugin(server_id: str, payload: dict[str, str]) -> dict[str, Any]:
    try:
        rec = manager.get_server_record(server_id)
        sdir = manager.get_server_dir(server_id)
        old_filename = (payload.get("filename") or "").strip()
        project_id = (payload.get("project_id") or "").strip()
        version_id = (payload.get("version_id") or "").strip() or None
        if not old_filename or not project_id:
            raise ValueError("업데이트할 플러그인 정보가 올바르지 않습니다.")

        was_disabled = old_filename.endswith(".disabled")

        if project_id == MINEKUBE_PROJECT_ID:
            res = await install_minekube_plugin(sdir, rec.get("mc_version", "1.21.4"), rec.get("software", "paper"))
            new_filename = res["installed_info"]["filename"]
            installed = res["installed_info"]
        else:
            installed = await install_modrinth_plugin(
                server_dir=sdir,
                project_id=project_id,
                mc_version=rec.get("mc_version"),
                software=rec.get("software", "paper"),
                version_id=version_id,
            )
            new_filename = installed["filename"]

        # Remove old jar if filename changed
        if old_filename != new_filename:
            try:
                delete_plugin(sdir, old_filename)
            except FileNotFoundError:
                pass

        # Preserve disabled state if the updated plugin was previously disabled
        if was_disabled:
            toggle_plugin(sdir, new_filename)

        return {"ok": True, "installed": installed, "plugins": list_plugins(sdir)}
    except Exception as exc:
        raise _handle_err(exc)


@app.post("/api/servers/{server_id}/plugins/upload")
async def api_upload_plugin(server_id: str, file: UploadFile = File(...)) -> dict[str, Any]:
    try:
        sdir = manager.get_server_dir(server_id)
        content = await file.read()
        info = save_uploaded_plugin(sdir, file.filename or "plugin.jar", content)
        return {"ok": True, "plugin": info, "plugins": list_plugins(sdir)}
    except Exception as exc:
        raise _handle_err(exc)


@app.post("/api/servers/{server_id}/plugins/{filename}/toggle")
async def api_toggle_plugin(server_id: str, filename: str) -> dict[str, Any]:
    try:
        sdir = manager.get_server_dir(server_id)
        res = toggle_plugin(sdir, filename)
        return {"ok": True, **res, "plugins": list_plugins(sdir)}
    except Exception as exc:
        raise _handle_err(exc)


@app.delete("/api/servers/{server_id}/plugins/{filename}")
async def api_delete_plugin(server_id: str, filename: str) -> dict[str, Any]:
    try:
        sdir = manager.get_server_dir(server_id)
        delete_plugin(sdir, filename)
        return {"ok": True, "plugins": list_plugins(sdir)}
    except Exception as exc:
        raise _handle_err(exc)


@app.get("/api/servers/{server_id}/modrinth/search")
async def api_modrinth_search(
    server_id: str,
    q: str = Query(default=""),
    sort: str = Query(default="downloads"),
    category: str = Query(default="all"),
    filter_version: bool = Query(default=True),
    limit: int = Query(default=24, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    try:
        rec = manager.get_server_record(server_id)
        mc_ver = rec.get("mc_version") if filter_version else None
        return await search_modrinth_plugins(
            query=q,
            mc_version=mc_ver,
            software=rec.get("software", "paper"),
            category=category,
            limit=limit,
            offset=offset,
            sort=sort,
        )
    except Exception as exc:
        raise _handle_err(exc)


@app.post("/api/servers/{server_id}/modrinth/install")
async def api_modrinth_install(server_id: str, req: ModrinthInstallRequest) -> dict[str, Any]:
    try:
        rec = manager.get_server_record(server_id)
        sdir = manager.get_server_dir(server_id)
        installed = await install_modrinth_plugin(
            server_dir=sdir,
            project_id=req.project_id,
            mc_version=rec.get("mc_version"),
            software=rec.get("software", "paper"),
            version_id=req.version_id,
        )
        return {"ok": True, "installed": installed, "plugins": list_plugins(sdir)}
    except Exception as exc:
        raise _handle_err(exc)


# ---------------------------------------------------------------------------
# World Backups & Restore
# ---------------------------------------------------------------------------

@app.get("/api/servers/{server_id}/backups")
async def api_list_backups(server_id: str) -> dict[str, Any]:
    try:
        manager.get_server_record(server_id)
        return {"backups": list_backups(server_id)}
    except Exception as exc:
        raise _handle_err(exc)


@app.post("/api/servers/{server_id}/backups")
async def api_create_backup(server_id: str, req: BackupCreateRequest) -> dict[str, Any]:
    try:
        sdir = manager.get_server_dir(server_id)
        rt = manager.get_runtime(server_id)
        if rt.status == "running":
            try:
                await manager.send_command(server_id, "save-all flush")
                await asyncio.sleep(1.5)
            except Exception:
                pass
        backup = await create_backup(server_id, sdir, req.note)
        return {"ok": True, "backup": backup, "backups": list_backups(server_id)}
    except Exception as exc:
        raise _handle_err(exc)


@app.post("/api/servers/{server_id}/backups/{backup_id}/restore")
async def api_restore_backup(server_id: str, backup_id: str) -> dict[str, Any]:
    try:
        rt = manager.get_runtime(server_id)
        if rt.status in ("starting", "running", "stopping"):
            raise RuntimeError("안전한 복원을 위해 먼저 서버를 정지해 주세요.")
        sdir = manager.get_server_dir(server_id)
        res = await restore_backup(server_id, sdir, backup_id)
        return {"ok": True, **res}
    except Exception as exc:
        raise _handle_err(exc)


@app.get("/api/servers/{server_id}/backups/{backup_id}/download")
async def api_download_backup(server_id: str, backup_id: str):
    try:
        manager.get_server_record(server_id)
        path = get_backup_path(server_id, backup_id)
        return FileResponse(path=str(path), filename=path.name, media_type="application/zip")
    except Exception as exc:
        raise _handle_err(exc)


@app.delete("/api/servers/{server_id}/backups/{backup_id}")
async def api_delete_backup(server_id: str, backup_id: str) -> dict[str, Any]:
    try:
        manager.get_server_record(server_id)
        delete_backup(server_id, backup_id)
        return {"ok": True, "backups": list_backups(server_id)}
    except Exception as exc:
        raise _handle_err(exc)


# ---------------------------------------------------------------------------
# External Access / Port Forwarding Helper (Minekube Connect, UPnP, Firewall)
# ---------------------------------------------------------------------------

@app.get("/api/network/diagnostics")
async def api_network_diagnostics(port: int = Query(default=25565, ge=1024, le=65535)) -> dict[str, Any]:
    try:
        return await get_network_diagnostics(port)
    except Exception as exc:
        raise _handle_err(exc)


@app.get("/api/servers/{server_id}/minekube")
async def api_get_minekube(
    server_id: str,
    check_update: bool = Query(default=True),
    force: bool = Query(default=False),
) -> dict[str, Any]:
    try:
        sdir = manager.get_server_dir(server_id)
        rt = manager.get_runtime(server_id)
        if check_update:
            return await get_minekube_state_with_update(sdir, rt.minekube_address, force_check=force)
        return get_minekube_state(sdir, rt.minekube_address)
    except Exception as exc:
        raise _handle_err(exc)


@app.post("/api/servers/{server_id}/minekube/install")
async def api_install_minekube(server_id: str) -> dict[str, Any]:
    try:
        rec = manager.get_server_record(server_id)
        sdir = manager.get_server_dir(server_id)
        res = await install_minekube_plugin(sdir, rec.get("mc_version", "1.21.4"), rec.get("software", "paper"))
        rt = manager.get_runtime(server_id)
        res["minekube"] = await get_minekube_state_with_update(sdir, rt.minekube_address, force_check=True)
        return {"ok": True, **res}
    except Exception as exc:
        raise _handle_err(exc)


@app.put("/api/servers/{server_id}/minekube/endpoint")
async def api_set_minekube_endpoint(server_id: str, payload: dict[str, str]) -> dict[str, Any]:
    try:
        sdir = manager.get_server_dir(server_id)
        mk = set_minekube_endpoint(sdir, payload.get("endpoint", ""))
        return {"ok": True, "minekube": mk}
    except Exception as exc:
        raise _handle_err(exc)


@app.delete("/api/servers/{server_id}/minekube")
async def api_remove_minekube(server_id: str) -> dict[str, Any]:
    try:
        sdir = manager.get_server_dir(server_id)
        mk = remove_minekube_plugin(sdir)
        return {"ok": True, "minekube": mk}
    except Exception as exc:
        raise _handle_err(exc)


@app.post("/api/network/upnp/add")
async def api_upnp_add(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        port = validate_port(payload.get("port", 25565))
        return await upnp_add_port_mapping(port)
    except Exception as exc:
        raise _handle_err(exc)


@app.post("/api/network/upnp/remove")
async def api_upnp_remove(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        port = validate_port(payload.get("port", 25565))
        return await upnp_remove_port_mapping(port)
    except Exception as exc:
        raise _handle_err(exc)


@app.post("/api/network/firewall/allow")
async def api_firewall_allow(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        port = validate_port(payload.get("port", 25565))
        return await asyncio.to_thread(add_windows_firewall_rule, port)
    except Exception as exc:
        raise _handle_err(exc)


@app.post("/api/network/firewall/remove")
async def api_firewall_remove(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        port = validate_port(payload.get("port", 25565))
        return await asyncio.to_thread(remove_windows_firewall_rule, port)
    except Exception as exc:
        raise _handle_err(exc)


@app.get("/api/servers/{server_id}/security-check")
async def api_security_check(server_id: str) -> dict[str, Any]:
    try:
        sdir = manager.get_server_dir(server_id)
        return get_security_checklist(sdir)
    except Exception as exc:
        raise _handle_err(exc)


@app.post("/api/servers/{server_id}/security-fix")
async def api_security_quick_fix(server_id: str) -> dict[str, Any]:
    try:
        sdir = manager.get_server_dir(server_id)
        write_properties(
            sdir,
            {
                "online-mode": "true",
                "white-list": "true",
                "enforce-whitelist": "true",
            },
        )
        rt = manager.get_runtime(server_id)
        if rt.status == "running":
            await manager.send_command(server_id, "whitelist on")
        return {
            "ok": True,
            "message": "정품 인증(online-mode)과 화이트리스트를 활성화했습니다! 플레이어 탭에서 친구 닉네임을 등록해 주세요.",
            "security": get_security_checklist(sdir),
        }
    except Exception as exc:
        raise _handle_err(exc)


# ---------------------------------------------------------------------------
# WebSocket Live Console & Metrics
# ---------------------------------------------------------------------------

@app.websocket("/ws/servers/{server_id}")
async def ws_server_stream(websocket: WebSocket, server_id: str) -> None:
    await websocket.accept()
    try:
        server_info = manager.get_server(server_id)
    except KeyError:
        await websocket.close(code=4004)
        return

    queue = manager.subscribe(server_id)
    try:
        await websocket.send_json({
            "type": "init",
            "server": server_info,
            "logs": manager.get_logs(server_id)[-400:],
        })

        async def receiver() -> None:
            while True:
                data = await websocket.receive_json()
                if data.get("type") == "command" and data.get("command"):
                    try:
                        await manager.send_command(server_id, str(data["command"]))
                    except Exception as exc:
                        await websocket.send_json({"type": "error", "message": str(exc)})

        async def sender() -> None:
            while True:
                event = await queue.get()
                await websocket.send_json(event)

        recv_task = asyncio.create_task(receiver())
        send_task = asyncio.create_task(sender())
        done, pending = await asyncio.wait([recv_task, send_task], return_when=asyncio.FIRST_COMPLETED)
        for p in pending:
            p.cancel()
    except WebSocketDisconnect:
        pass
    finally:
        manager.unsubscribe(server_id, queue)


# ---------------------------------------------------------------------------
# Static Frontend Mounting
# ---------------------------------------------------------------------------

if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/", response_class=HTMLResponse)
async def serve_index():
    index_file = FRONTEND_DIR / "index.html"
    if not index_file.exists():
        return HTMLResponse("<h1>MCServer Studio UI not found</h1>", status_code=404)
    return HTMLResponse(index_file.read_text(encoding="utf-8"))
