from __future__ import annotations

import asyncio
import os
import re
import shlex
import shutil
import subprocess
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import psutil

from .backup_manager import create_backup
from .config import SERVERS_DIR, detect_java, load_registry, save_registry
from .downloads import download_file_with_progress, resolve_download_info
from .models import ChangeVersionRequest, CreateServerRequest, UpdateServerConfigRequest
from .properties_manager import read_properties, write_properties

# Aikar's recommended JVM flags for Paper/Purpur
AIKAR_FLAGS = [
    "-XX:+UseG1GC",
    "-XX:+ParallelRefProcEnabled",
    "-XX:MaxGCPauseMillis=200",
    "-XX:+UnlockExperimentalVMOptions",
    "-XX:+DisableExplicitGC",
    "-XX:+AlwaysPreTouch",
    "-XX:G1NewSizePercent=30",
    "-XX:G1MaxNewSizePercent=40",
    "-XX:G1HeapRegionSize=8M",
    "-XX:G1ReservePercent=20",
    "-XX:G1HeapWastePercent=5",
    "-XX:G1MixedGCCountTarget=4",
    "-XX:InitiatingHeapOccupancyPercent=15",
    "-XX:G1MixedGCLiveThresholdPercent=90",
    "-XX:G1RSetUpdatingPauseTimePercent=5",
    "-XX:SurvivorRatio=32",
    "-XX:+PerfDisableSharedMem",
    "-XX:MaxTenuringThreshold=1",
    "-Dusing.aikars.flags=https://mcflags.emc.gs",
    "-Daikars.new.flags=true",
]

ANSI_ESCAPE_RE = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
JOIN_RE = re.compile(r":\s+([A-Za-z0-9_]{2,20})\s+joined the game")
LEAVE_RE = re.compile(r":\s+([A-Za-z0-9_]{2,20})\s+left the game")
DONE_RE = re.compile(r'Done \([\d.]+s\)! For help, type "help"')
PORT_ERR_RE = re.compile(r"FAILED TO BIND TO PORT|Perhaps a server is already running", re.I)
MINEKUBE_ADDR_RE = re.compile(r"([a-z0-9][a-z0-9-]*\.play\.minekube\.net)", re.I)


def _classify_log(line: str) -> str:
    upper = line.upper()
    if "ERROR" in upper or "SEVERE" in upper or "EXCEPTION" in upper or "FAILED TO BIND" in upper:
        return "error"
    if "WARN" in upper:
        return "warn"
    if "JOINED THE GAME" in upper or "LEFT THE GAME" in upper or "DONE (" in upper:
        return "success"
    return "info"


@dataclass
class ServerRuntime:
    server_id: str
    status: str = "stopped"  # stopped | starting | running | stopping | crashed
    process: Optional[asyncio.subprocess.Process] = None
    ps_proc: Optional[psutil.Process] = None
    started_at: Optional[float] = None
    logs: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=1500))
    online_players: dict[str, dict[str, Any]] = field(default_factory=dict)
    subscribers: set[asyncio.Queue] = field(default_factory=set)
    cpu_percent: float = 0.0
    ram_used_mb: float = 0.0
    reader_task: Optional[asyncio.Task] = None
    wait_task: Optional[asyncio.Task] = None
    auto_backup_task: Optional[asyncio.Task] = None
    last_exit_code: Optional[int] = None
    minekube_address: str = ""


class ServerManager:
    def __init__(self) -> None:
        self.registry: dict[str, Any] = load_registry()
        self.runtimes: dict[str, ServerRuntime] = {}
        self.creation_tasks: dict[str, dict[str, Any]] = {}
        self._metrics_task: Optional[asyncio.Task] = None

        for sid in self.registry.get("servers", {}):
            self.runtimes[sid] = ServerRuntime(server_id=sid)

    def start_background_tasks(self) -> None:
        if self._metrics_task is None or self._metrics_task.done():
            self._metrics_task = asyncio.create_task(self._metrics_loop())

    async def shutdown_all(self) -> None:
        if self._metrics_task:
            self._metrics_task.cancel()
        running = [sid for sid, rt in self.runtimes.items() if rt.status in ("starting", "running")]
        if running:
            await asyncio.gather(*(self.stop_server(sid, timeout=15.0) for sid in running), return_exceptions=True)

    def _save(self) -> None:
        save_registry(self.registry)

    def get_server_record(self, server_id: str) -> dict[str, Any]:
        rec = self.registry.get("servers", {}).get(server_id)
        if not rec:
            raise KeyError("서버를 찾을 수 없습니다.")
        return rec

    def get_server_dir(self, server_id: str) -> Path:
        rec = self.get_server_record(server_id)
        return SERVERS_DIR / rec["folder"]

    def get_runtime(self, server_id: str) -> ServerRuntime:
        if server_id not in self.runtimes:
            self.runtimes[server_id] = ServerRuntime(server_id=server_id)
        return self.runtimes[server_id]

    def _serialize_server(self, server_id: str) -> dict[str, Any]:
        rec = self.get_server_record(server_id)
        rt = self.get_runtime(server_id)
        sdir = self.get_server_dir(server_id)
        props = read_properties(sdir) if sdir.exists() else {}
        uptime = int(time.time() - rt.started_at) if rt.started_at and rt.status in ("starting", "running") else 0
        return {
            **rec,
            "path": str(sdir),
            "port": int(props.get("server-port", rec.get("port", 25565)) or 25565),
            "max_players": int(props.get("max-players", 20) or 20),
            "motd": props.get("motd", ""),
            "status": rt.status,
            "uptime": uptime,
            "online_count": len(rt.online_players),
            "online_players": list(rt.online_players.values()),
            "cpu_percent": round(rt.cpu_percent, 1),
            "ram_used_mb": round(rt.ram_used_mb, 1),
            "minekube_address": rt.minekube_address,
        }

    def list_servers(self) -> list[dict[str, Any]]:
        servers = [self._serialize_server(sid) for sid in self.registry.get("servers", {})]
        servers.sort(key=lambda s: s.get("created_at", ""), reverse=True)
        return servers

    def get_server(self, server_id: str) -> dict[str, Any]:
        return self._serialize_server(server_id)

    def start_create_server_task(self, req: CreateServerRequest) -> dict[str, Any]:
        if not req.accept_eula:
            raise ValueError("마인크래프트 서버를 실행하려면 Mojang EULA에 동의해야 합니다.")
        task_id = uuid.uuid4().hex[:12]
        state: dict[str, Any] = {
            "task_id": task_id,
            "status": "queued",
            "stage": "서버 정보 확인 중...",
            "progress": 0,
            "downloaded": 0,
            "total": 0,
            "server_id": None,
            "error": None,
        }
        self.creation_tasks[task_id] = state
        asyncio.create_task(self._run_create_server(task_id, req))
        return state

    def get_creation_task(self, task_id: str) -> dict[str, Any]:
        task = self.creation_tasks.get(task_id)
        if not task:
            raise KeyError("생성 작업을 찾을 수 없습니다.")
        return task

    async def _run_create_server(self, task_id: str, req: CreateServerRequest) -> None:
        task = self.creation_tasks[task_id]
        try:
            task["status"] = "downloading"
            task["stage"] = f"{req.software.capitalize()} {req.mc_version} 최신 빌드 조회 중..."
            dl_info = await resolve_download_info(req.software, req.mc_version)

            server_id = uuid.uuid4().hex[:10]
            slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", req.name.strip())[:24].strip("_") or "server"
            folder_name = f"{slug}_{server_id[:6]}"
            server_dir = SERVERS_DIR / folder_name
            server_dir.mkdir(parents=True, exist_ok=True)
            (server_dir / "plugins").mkdir(exist_ok=True)

            jar_name = dl_info["filename"]
            jar_path = server_dir / jar_name
            task["stage"] = f"{jar_name} 다운로드 중..."

            def on_progress(done: int, total: int) -> None:
                task["downloaded"] = done
                task["total"] = total
                if total > 0:
                    task["progress"] = min(95, int((done / total) * 90) + 5)

            await download_file_with_progress(dl_info["url"], jar_path, on_progress)

            task["stage"] = "EULA 및 기본 설정 파일 생성 중..."
            task["progress"] = 96

            (server_dir / "eula.txt").write_text(
                f"# Accepted via MCServer Studio on {datetime.now().isoformat(timespec='seconds')}\neula=true\n",
                encoding="utf-8",
            )

            write_properties(
                server_dir,
                {
                    "server-port": str(req.port),
                    "motd": req.motd.strip() or f"{req.name} - MCServer Studio",
                },
            )

            record = {
                "id": server_id,
                "name": req.name.strip(),
                "folder": folder_name,
                "software": req.software,
                "mc_version": req.mc_version,
                "build": dl_info["build"],
                "jar_file": jar_name,
                "ram_mb": req.ram_mb,
                "port": req.port,
                "use_aikar_flags": req.use_aikar_flags,
                "java_path": req.java_path or "",
                "custom_jvm_args": "",
                "auto_backup_minutes": req.auto_backup_minutes,
                "created_at": datetime.now().isoformat(timespec="seconds"),
            }
            self.registry.setdefault("servers", {})[server_id] = record
            self.runtimes[server_id] = ServerRuntime(server_id=server_id)
            self._save()

            task["progress"] = 100
            task["stage"] = "서버 생성 완료!"
            task["status"] = "completed"
            task["server_id"] = server_id
        except Exception as exc:
            task["status"] = "failed"
            task["error"] = str(exc)
            task["stage"] = f"오류: {exc}"

    def update_server_config(self, server_id: str, req: UpdateServerConfigRequest) -> dict[str, Any]:
        rec = self.get_server_record(server_id)
        if req.name is not None:
            rec["name"] = req.name.strip()
        if req.ram_mb is not None:
            rec["ram_mb"] = req.ram_mb
        if req.use_aikar_flags is not None:
            rec["use_aikar_flags"] = req.use_aikar_flags
        if req.java_path is not None:
            rec["java_path"] = req.java_path.strip()
        if req.custom_jvm_args is not None:
            rec["custom_jvm_args"] = req.custom_jvm_args.strip()
        if req.auto_backup_minutes is not None:
            rec["auto_backup_minutes"] = req.auto_backup_minutes
            rt = self.get_runtime(server_id)
            if rt.status == "running":
                self._restart_auto_backup_loop(server_id)
        self._save()
        return self._serialize_server(server_id)

    def start_change_version_task(self, server_id: str, req: ChangeVersionRequest) -> dict[str, Any]:
        self.get_server_record(server_id)
        rt = self.get_runtime(server_id)
        if rt.status in ("starting", "running", "stopping"):
            raise RuntimeError("서버 버전을 변경하려면 먼저 서버를 정지해 주세요.")

        task_id = uuid.uuid4().hex[:12]
        state: dict[str, Any] = {
            "task_id": task_id,
            "status": "queued",
            "stage": "버전 정보 확인 중...",
            "progress": 0,
            "downloaded": 0,
            "total": 0,
            "server_id": server_id,
            "error": None,
        }
        self.creation_tasks[task_id] = state
        asyncio.create_task(self._run_change_version(task_id, server_id, req))
        return state

    async def _run_change_version(self, task_id: str, server_id: str, req: ChangeVersionRequest) -> None:
        task = self.creation_tasks[task_id]
        try:
            rec = self.get_server_record(server_id)
            sdir = self.get_server_dir(server_id)

            task["status"] = "downloading"
            task["stage"] = f"{req.software.capitalize()} {req.mc_version} 최신 빌드 조회 중..."
            task["progress"] = 5
            dl_info = await resolve_download_info(req.software, req.mc_version)

            new_jar_name = dl_info["filename"]
            new_jar_path = sdir / new_jar_name
            task["stage"] = f"{new_jar_name} 다운로드 중..."

            def on_progress(done: int, total: int) -> None:
                task["downloaded"] = done
                task["total"] = total
                if total > 0:
                    task["progress"] = min(92, int((done / total) * 85) + 7)

            await download_file_with_progress(dl_info["url"], new_jar_path, on_progress)

            task["stage"] = "기존 서버 JAR 정리 및 설정 반영 중..."
            task["progress"] = 95

            old_jar_name = rec.get("jar_file", "")
            if old_jar_name and old_jar_name != new_jar_name:
                old_jar_path = sdir / old_jar_name
                if old_jar_path.exists():
                    try:
                        old_jar_path.unlink()
                    except Exception:
                        pass

            rec["software"] = req.software
            rec["mc_version"] = req.mc_version
            rec["build"] = dl_info["build"]
            rec["jar_file"] = new_jar_name
            self._save()

            self._append_log(
                server_id,
                f"[MCServer Studio] 서버 버전을 {req.software.upper()} {req.mc_version} (빌드 {dl_info['build']})로 변경했습니다.",
                level="success",
            )
            self._emit(server_id, {"type": "status", "server": self._serialize_server(server_id)})

            task["progress"] = 100
            task["stage"] = f"{req.software.upper()} {req.mc_version} 변경 완료!"
            task["status"] = "completed"
        except Exception as exc:
            task["status"] = "failed"
            task["error"] = str(exc)
            task["stage"] = f"오류: {exc}"

    async def delete_server(self, server_id: str) -> None:
        rt = self.get_runtime(server_id)
        if rt.status in ("starting", "running", "stopping"):
            raise RuntimeError("실행 중인 서버는 삭제할 수 없습니다. 먼저 서버를 정지해 주세요.")
        sdir = self.get_server_dir(server_id)
        del self.registry["servers"][server_id]
        self.runtimes.pop(server_id, None)
        self._save()
        if sdir.exists():
            await asyncio.to_thread(shutil.rmtree, sdir, True)

    def _emit(self, server_id: str, event: dict[str, Any]) -> None:
        rt = self.get_runtime(server_id)
        dead: list[asyncio.Queue] = []
        for q in rt.subscribers:
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                dead.append(q)
        for q in dead:
            rt.subscribers.discard(q)

    def _append_log(self, server_id: str, text: str, level: Optional[str] = None) -> None:
        rt = self.get_runtime(server_id)
        clean = ANSI_ESCAPE_RE.sub("", text).rstrip("\r\n")
        if not clean:
            return
        entry = {
            "ts": datetime.now().strftime("%H:%M:%S"),
            "level": level or _classify_log(clean),
            "text": clean,
        }
        rt.logs.append(entry)
        self._emit(server_id, {"type": "log", "entry": entry})

    def subscribe(self, server_id: str) -> asyncio.Queue:
        rt = self.get_runtime(server_id)
        q: asyncio.Queue = asyncio.Queue(maxsize=500)
        rt.subscribers.add(q)
        return q

    def unsubscribe(self, server_id: str, q: asyncio.Queue) -> None:
        rt = self.runtimes.get(server_id)
        if rt:
            rt.subscribers.discard(q)

    def get_logs(self, server_id: str) -> list[dict[str, Any]]:
        rt = self.get_runtime(server_id)
        return list(rt.logs)

    async def start_server(self, server_id: str) -> dict[str, Any]:
        rec = self.get_server_record(server_id)
        rt = self.get_runtime(server_id)
        if rt.status in ("starting", "running"):
            raise RuntimeError("서버가 이미 실행 중입니다.")

        sdir = self.get_server_dir(server_id)
        jar_path = sdir / rec["jar_file"]
        if not jar_path.exists():
            raise FileNotFoundError(f"서버 JAR 파일을 찾을 수 없습니다: {jar_path.name}")

        java_exec = rec.get("java_path") or detect_java().get("path")
        if not java_exec:
            raise RuntimeError("시스템에서 Java를 찾을 수 없습니다. Java 21 이상을 설치해 주세요.")

        # Ensure eula.txt is accepted
        eula_path = sdir / "eula.txt"
        if not eula_path.exists() or "eula=true" not in eula_path.read_text(encoding="utf-8", errors="ignore"):
            eula_path.write_text("eula=true\n", encoding="utf-8")

        ram_mb = int(rec.get("ram_mb", 4096))
        cmd = [java_exec, f"-Xms{min(ram_mb, 1024)}M", f"-Xmx{ram_mb}M"]
        if rec.get("use_aikar_flags", True):
            cmd.extend(AIKAR_FLAGS)
        if rec.get("custom_jvm_args"):
            try:
                cmd.extend(shlex.split(rec["custom_jvm_args"]))
            except Exception:
                cmd.extend(rec["custom_jvm_args"].split())
        cmd.extend(["-Dfile.encoding=UTF-8", "-jar", rec["jar_file"], "--nogui"])

        rt.status = "starting"
        rt.started_at = time.time()
        rt.online_players.clear()
        rt.cpu_percent = 0.0
        rt.ram_used_mb = 0.0
        rt.last_exit_code = None
        rt.minekube_address = ""

        self._append_log(
            server_id,
            f"[MCServer Studio] 서버 시작 중... ({rec['software'].upper()} {rec['mc_version']}, RAM {ram_mb}MB)",
            level="system",
        )
        self._emit(server_id, {"type": "status", "server": self._serialize_server(server_id)})

        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=str(sdir),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            creationflags=creationflags,
        )
        rt.process = proc
        try:
            rt.ps_proc = psutil.Process(proc.pid)
            rt.ps_proc.cpu_percent(interval=None)
        except Exception:
            rt.ps_proc = None

        rt.reader_task = asyncio.create_task(self._read_stdout(server_id, proc))
        rt.wait_task = asyncio.create_task(self._wait_process(server_id, proc))
        self._restart_auto_backup_loop(server_id)
        return self._serialize_server(server_id)

    async def _read_stdout(self, server_id: str, proc: asyncio.subprocess.Process) -> None:
        rt = self.get_runtime(server_id)
        assert proc.stdout is not None
        try:
            while True:
                raw = await proc.stdout.readline()
                if not raw:
                    break
                line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                self._append_log(server_id, line)
                self._parse_log_events(server_id, rt, line)
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            self._append_log(server_id, f"[MCServer Studio] 로그 읽기 오류: {exc}", level="error")

    def _parse_log_events(self, server_id: str, rt: ServerRuntime, line: str) -> None:
        clean = ANSI_ESCAPE_RE.sub("", line)
        if rt.status == "starting" and DONE_RE.search(clean):
            rt.status = "running"
            self._append_log(server_id, "[MCServer Studio] 서버 준비 완료! 이제 접속할 수 있습니다.", level="success")
            self._emit(server_id, {"type": "status", "server": self._serialize_server(server_id)})

        if PORT_ERR_RE.search(clean):
            self._append_log(
                server_id,
                "[MCServer Studio] 포트 충돌 감지: 서버 설정에서 포트를 변경하거나 기존 서버를 종료해 주세요.",
                level="error",
            )

        jm = JOIN_RE.search(clean)
        if jm:
            name = jm.group(1)
            rt.online_players[name.lower()] = {
                "name": name,
                "joined_at": datetime.now().strftime("%H:%M:%S"),
            }
            self._emit(server_id, {"type": "players", "online": list(rt.online_players.values())})

        lm = LEAVE_RE.search(clean)
        if lm:
            name = lm.group(1)
            rt.online_players.pop(name.lower(), None)
            self._emit(server_id, {"type": "players", "online": list(rt.online_players.values())})

        mk = MINEKUBE_ADDR_RE.search(clean)
        if mk:
            addr = mk.group(1).lower()
            if addr != rt.minekube_address:
                rt.minekube_address = addr
                self._emit(server_id, {"type": "minekube", "address": addr})

    async def _wait_process(self, server_id: str, proc: asyncio.subprocess.Process) -> None:
        rt = self.get_runtime(server_id)
        code = await proc.wait()
        rt.last_exit_code = code
        prev_status = rt.status
        rt.process = None
        rt.ps_proc = None
        rt.online_players.clear()
        rt.cpu_percent = 0.0
        rt.ram_used_mb = 0.0
        rt.started_at = None

        if rt.auto_backup_task:
            rt.auto_backup_task.cancel()
            rt.auto_backup_task = None

        if prev_status == "stopping" or code == 0:
            rt.status = "stopped"
            self._append_log(server_id, f"[MCServer Studio] 서버가 정상 종료되었습니다. (종료 코드: {code})", level="system")
        else:
            rt.status = "crashed"
            self._append_log(
                server_id,
                f"[MCServer Studio] 서버가 예기치 않게 종료되었습니다. (종료 코드: {code})",
                level="error",
            )
        self._emit(server_id, {"type": "status", "server": self._serialize_server(server_id)})

    async def send_command(self, server_id: str, command: str) -> None:
        rt = self.get_runtime(server_id)
        if not rt.process or rt.process.stdin is None or rt.status not in ("starting", "running", "stopping"):
            raise RuntimeError("서버가 실행 중이 아닙니다.")
        clean_cmd = command.strip().lstrip("/")
        if not clean_cmd:
            return
        self._append_log(server_id, f"> {clean_cmd}", level="command")
        rt.process.stdin.write((clean_cmd + "\n").encode("utf-8"))
        await rt.process.stdin.drain()

    async def stop_server(self, server_id: str, timeout: float = 30.0) -> dict[str, Any]:
        rt = self.get_runtime(server_id)
        if not rt.process or rt.status in ("stopped", "crashed"):
            rt.status = "stopped"
            return self._serialize_server(server_id)

        rt.status = "stopping"
        self._append_log(server_id, "[MCServer Studio] 안전한 서버 종료 요청 중 (stop)...", level="system")
        self._emit(server_id, {"type": "status", "server": self._serialize_server(server_id)})

        try:
            await self.send_command(server_id, "stop")
        except Exception:
            pass

        try:
            await asyncio.wait_for(rt.process.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            self._append_log(server_id, "[MCServer Studio] 종료 시간 초과 — 프로세스를 강제 종료합니다.", level="warn")
            await self.kill_server(server_id)

        return self._serialize_server(server_id)

    async def kill_server(self, server_id: str) -> dict[str, Any]:
        rt = self.get_runtime(server_id)
        if rt.process:
            rt.status = "stopping"
            try:
                rt.process.kill()
                await asyncio.wait_for(rt.process.wait(), timeout=5.0)
            except Exception:
                pass
        rt.status = "stopped"
        self._append_log(server_id, "[MCServer Studio] 서버가 강제 종료되었습니다.", level="warn")
        self._emit(server_id, {"type": "status", "server": self._serialize_server(server_id)})
        return self._serialize_server(server_id)

    async def restart_server(self, server_id: str) -> dict[str, Any]:
        rt = self.get_runtime(server_id)
        if rt.status in ("starting", "running"):
            await self.stop_server(server_id)
            await asyncio.sleep(1.0)
        return await self.start_server(server_id)

    def _restart_auto_backup_loop(self, server_id: str) -> None:
        rt = self.get_runtime(server_id)
        if rt.auto_backup_task:
            rt.auto_backup_task.cancel()
            rt.auto_backup_task = None
        rec = self.get_server_record(server_id)
        minutes = int(rec.get("auto_backup_minutes") or 0)
        if minutes > 0:
            rt.auto_backup_task = asyncio.create_task(self._auto_backup_worker(server_id, minutes))

    async def _auto_backup_worker(self, server_id: str, minutes: int) -> None:
        try:
            while True:
                await asyncio.sleep(minutes * 60)
                rt = self.get_runtime(server_id)
                if rt.status != "running":
                    continue
                self._append_log(server_id, "[MCServer Studio] 예약된 자동 백업을 시작합니다...", level="system")
                try:
                    await self.send_command(server_id, "save-all flush")
                    await asyncio.sleep(2.0)
                    b = await create_backup(server_id, self.get_server_dir(server_id), "자동 백업", auto=True)
                    self._append_log(
                        server_id,
                        f"[MCServer Studio] 자동 백업 완료: {b['filename']}",
                        level="success",
                    )
                except Exception as exc:
                    self._append_log(server_id, f"[MCServer Studio] 자동 백업 실패: {exc}", level="warn")
        except asyncio.CancelledError:
            pass

    async def _metrics_loop(self) -> None:
        cpu_cores = psutil.cpu_count(logical=True) or 1
        while True:
            try:
                await asyncio.sleep(1.5)
                for sid, rt in list(self.runtimes.items()):
                    if rt.status in ("starting", "running", "stopping") and rt.ps_proc:
                        try:
                            raw_cpu = rt.ps_proc.cpu_percent(interval=None)
                            rt.cpu_percent = min(100.0, raw_cpu / cpu_cores)
                            mem = rt.ps_proc.memory_info()
                            rt.ram_used_mb = mem.rss / (1024 * 1024)
                        except (psutil.NoSuchProcess, psutil.AccessDenied):
                            rt.cpu_percent = 0.0
                            rt.ram_used_mb = 0.0
                    else:
                        rt.cpu_percent = 0.0
                        rt.ram_used_mb = 0.0

                    if rt.subscribers:
                        uptime = (
                            int(time.time() - rt.started_at)
                            if rt.started_at and rt.status in ("starting", "running")
                            else 0
                        )
                        self._emit(
                            sid,
                            {
                                "type": "metrics",
                                "status": rt.status,
                                "cpu_percent": round(rt.cpu_percent, 1),
                                "ram_used_mb": round(rt.ram_used_mb, 1),
                                "uptime": uptime,
                                "online_count": len(rt.online_players),
                            },
                        )
            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(2.0)
