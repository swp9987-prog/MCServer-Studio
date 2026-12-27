from __future__ import annotations

import asyncio
import os
import re
import socket
import subprocess
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Optional

import httpx

from .config import RESOURCE_DIR, get_local_ip
from .downloads import USER_AGENT
from .plugin_manager import (
    _inspect_plugin_jar,
    _normalize_ver,
    fetch_modrinth_latest_version,
    install_modrinth_plugin,
)
from .properties_manager import read_properties, write_properties

MINEKUBE_PROJECT_ID = "PuSyuNRf"
ENDPOINT_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,31}$")
SPIGOT_PROFILE_CLASS_ENTRY = "com/minekube/connect/util/SpigotGameProfiles.class"
SPIGOT_PROFILE_PATCH_FILE = RESOURCE_DIR / "backend" / "patches" / "SpigotGameProfiles.class"

# Track UPnP ports opened during this session so they are automatically closed on shutdown
_ACTIVE_UPNP_PORTS: set[int] = set()


def validate_port(port: int) -> int:
    p = int(port)
    if p < 1024 or p > 65535:
        raise ValueError("포트 번호는 1024~65535 범위여야 합니다.")
    return p


async def get_public_ip() -> str:
    for url in ("https://api.ipify.org?format=json", "https://ifconfig.me/ip"):
        try:
            async with httpx.AsyncClient(timeout=5.0, headers={"User-Agent": USER_AGENT}) as client:
                r = await client.get(url)
                if r.status_code == 200:
                    if "json" in url:
                        return r.json().get("ip", "")
                    return r.text.strip()
        except Exception:
            continue
    return ""


def get_default_gateway() -> str:
    """Detect Windows default gateway IP (usually router admin page)."""
    if os.name != "nt":
        return ""
    try:
        proc = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "(Get-NetRoute -DestinationPrefix '0.0.0.0/0' | Sort-Object RouteMetric | Select-Object -First 1).NextHop",
            ],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        gw = proc.stdout.strip()
        if re.match(r"^\d+\.\d+\.\d+\.\d+$", gw):
            return gw
    except Exception:
        pass
    try:
        proc = subprocess.run(
            ["ipconfig"],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        m = re.search(r"(?:Default Gateway|기본 게이트웨이)[^\d]*(\d+\.\d+\.\d+\.\d+)", proc.stdout)
        if m:
            return m.group(1)
    except Exception:
        pass
    return ""


# ---------------------------------------------------------------------------
# Minekube Connect (No port-forwarding, No client install, ~33ms Asia edge)
# ---------------------------------------------------------------------------

def _find_minekube_jars(server_dir: Path) -> list[Path]:
    pdir = server_dir / "plugins"
    if not pdir.exists():
        return []
    matches: list[Path] = []
    for p in pdir.iterdir():
        if not p.is_file():
            continue
        low = p.name.lower()
        if low.startswith("connect-") and (low.endswith(".jar") or low.endswith(".jar.disabled")):
            matches.append(p)
    return matches


def get_minekube_state(server_dir: Path, detected_address: str = "") -> dict[str, Any]:
    jars = _find_minekube_jars(server_dir)
    installed = len(jars) > 0
    enabled = any(p.name.lower().endswith(".jar") for p in jars)
    filename = jars[0].name if jars else ""

    endpoint = ""
    cfg_path = server_dir / "plugins" / "connect" / "config.yml"
    if cfg_path.exists():
        try:
            for line in cfg_path.read_text(encoding="utf-8", errors="replace").splitlines():
                stripped = line.strip()
                if stripped.startswith("endpoint:"):
                    val = stripped.split(":", 1)[1].strip().strip("'\"")
                    if val and "${" not in val:
                        endpoint = val
                    break
        except Exception:
            pass

    address = detected_address or (f"{endpoint}.play.minekube.net" if endpoint else "")
    installed_version = ""
    if jars:
        meta = _inspect_plugin_jar(jars[0])
        installed_version = meta.get("version", "")

    return {
        "installed": installed,
        "enabled": enabled,
        "filename": filename,
        "installed_version": installed_version,
        "endpoint": endpoint,
        "address": address,
    }


async def get_minekube_state_with_update(
    server_dir: Path,
    detected_address: str = "",
    force_check: bool = False,
) -> dict[str, Any]:
    state = get_minekube_state(server_dir, detected_address)
    try:
        latest = await fetch_modrinth_latest_version(MINEKUBE_PROJECT_ID, force=force_check)
        latest_ver = latest.get("version_number", "")
        cur_ver = state.get("installed_version", "")
        update_available = bool(
            state["installed"]
            and cur_ver
            and latest_ver
            and _normalize_ver(cur_ver) != _normalize_ver(latest_ver)
        )
        state.update({
            "latest_version": latest_ver,
            "latest_date": latest.get("date_published", ""),
            "latest_mc_versions": (latest.get("game_versions") or [])[:6],
            "update_available": update_available,
        })
    except Exception:
        state.update({
            "latest_version": "",
            "latest_date": "",
            "latest_mc_versions": [],
            "update_available": False,
        })
    return state


def _patch_connect_spigot_jar(jar_path: Path) -> bool:
    """Apply MIT-licensed SpigotGameProfiles reflection fix for Paper 1.21.9+ / 26.x if needed."""
    if not SPIGOT_PROFILE_PATCH_FILE.exists() or not jar_path.exists():
        return False
    try:
        with zipfile.ZipFile(jar_path, "r") as zin:
            if SPIGOT_PROFILE_CLASS_ENTRY not in zin.namelist():
                return False
            orig_bytes = zin.read(SPIGOT_PROFILE_CLASS_ENTRY)
            patch_bytes = SPIGOT_PROFILE_PATCH_FILE.read_bytes()
            # Only patch jars containing the unpatched addProperty(Object, String, Property) signature
            if orig_bytes == patch_bytes or b"setAccessible" in orig_bytes:
                return False

            tmp_jar = jar_path.with_suffix(".jar.patching")
            with zipfile.ZipFile(tmp_jar, "w") as zout:
                for item in zin.infolist():
                    if item.filename == SPIGOT_PROFILE_CLASS_ENTRY:
                        zout.writestr(item, patch_bytes)
                    else:
                        zout.writestr(item, zin.read(item.filename))
        tmp_jar.replace(jar_path)
        return True
    except Exception:
        return False


async def install_minekube_plugin(server_dir: Path, mc_version: str, software: str = "paper") -> dict[str, Any]:
    installed = await install_modrinth_plugin(
        server_dir=server_dir,
        project_id=MINEKUBE_PROJECT_ID,
        mc_version=mc_version,
        software=software,
    )
    jar_path = server_dir / "plugins" / installed["filename"]
    patched = await asyncio.to_thread(_patch_connect_spigot_jar, jar_path)

    # Minekube Connect requires enforce-secure-profile=false on MC 1.19+
    write_properties(server_dir, {"enforce-secure-profile": "false"})

    # Remove any old disabled copy so only one active jar remains
    for p in _find_minekube_jars(server_dir):
        if p.name != installed["filename"]:
            try:
                p.unlink()
            except Exception:
                pass
    return {
        "installed_info": {**installed, "patched_authlib7": patched},
        "minekube": get_minekube_state(server_dir),
    }


def set_minekube_endpoint(server_dir: Path, endpoint: str) -> dict[str, Any]:
    clean = endpoint.strip().lower()
    if not ENDPOINT_RE.match(clean):
        raise ValueError("서버 주소 이름은 영문 소문자, 숫자, 하이픈(-)만 사용 가능하며 3~32자여야 합니다.")

    cfg_dir = server_dir / "plugins" / "connect"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = cfg_dir / "config.yml"

    if cfg_path.exists():
        lines = cfg_path.read_text(encoding="utf-8", errors="replace").splitlines()
        replaced = False
        new_lines = []
        for line in lines:
            if line.strip().startswith("endpoint:"):
                new_lines.append(f"endpoint: {clean}")
                replaced = True
            else:
                new_lines.append(line)
        if not replaced:
            new_lines.insert(0, f"endpoint: {clean}")
        cfg_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    else:
        cfg_path.write_text(
            f"# Configured by MCServer Studio\nendpoint: {clean}\nallow-offline-mode-players: false\n",
            encoding="utf-8",
        )

    return get_minekube_state(server_dir)


def remove_minekube_plugin(server_dir: Path) -> dict[str, Any]:
    for p in _find_minekube_jars(server_dir):
        p.unlink(missing_ok=True)
    return get_minekube_state(server_dir)


# ---------------------------------------------------------------------------
# Windows Firewall (TCP Only)
# ---------------------------------------------------------------------------

def check_windows_firewall_rule(port: int) -> dict[str, Any]:
    port = validate_port(port)
    if os.name != "nt":
        return {"supported": False, "allowed": False, "message": "Windows 전용 기능입니다."}
    rule_name = f"MCServer Studio Port {port}"
    try:
        proc = subprocess.run(
            ["netsh", "advfirewall", "firewall", "show", "rule", f"name={rule_name} (TCP)"],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        allowed = proc.returncode == 0 and rule_name in (proc.stdout or "")
        return {
            "supported": True,
            "allowed": allowed,
            "rule_name": rule_name,
        }
    except Exception as exc:
        return {"supported": True, "allowed": False, "error": str(exc)}


def add_windows_firewall_rule(port: int) -> dict[str, Any]:
    """Open Windows UAC prompt to add inbound TCP-only firewall rule for Minecraft Java."""
    port = validate_port(port)
    if os.name != "nt":
        raise RuntimeError("Windows 환경에서만 방화벽 규칙 자동 추가를 지원합니다.")
    rule_tcp = f"MCServer Studio Port {port} (TCP)"
    rule_udp = f"MCServer Studio Port {port} (UDP)"
    netsh_cmd = (
        f'netsh advfirewall firewall delete rule name="{rule_tcp}" >nul 2>&1 & '
        f'netsh advfirewall firewall delete rule name="{rule_udp}" >nul 2>&1 & '
        f'netsh advfirewall firewall add rule name="{rule_tcp}" dir=in action=allow protocol=TCP localport={port}'
    )
    ps_cmd = f"Start-Process cmd -ArgumentList '/c {netsh_cmd}' -Verb RunAs -Wait"
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_cmd],
        capture_output=True,
        text=True,
        timeout=60,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if proc.returncode != 0:
        raise RuntimeError("관리자 권한 승인이 취소되었거나 방화벽 설정에 실패했습니다.")
    return {
        "ok": True,
        "port": port,
        "message": f"Windows 방화벽에서 TCP {port} 포트만 최소 권한으로 허용했습니다.",
    }


def remove_windows_firewall_rule(port: int) -> dict[str, Any]:
    """Remove previously added Windows firewall rules for the Minecraft port."""
    port = validate_port(port)
    if os.name != "nt":
        raise RuntimeError("Windows 환경에서만 지원합니다.")
    rule_tcp = f"MCServer Studio Port {port} (TCP)"
    rule_udp = f"MCServer Studio Port {port} (UDP)"
    netsh_cmd = (
        f'netsh advfirewall firewall delete rule name="{rule_tcp}" >nul 2>&1 & '
        f'netsh advfirewall firewall delete rule name="{rule_udp}" >nul 2>&1'
    )
    ps_cmd = f"Start-Process cmd -ArgumentList '/c {netsh_cmd}' -Verb RunAs -Wait"
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_cmd],
        capture_output=True,
        text=True,
        timeout=60,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if proc.returncode != 0:
        raise RuntimeError("관리자 권한 승인이 취소되었거나 방화벽 규칙 제거에 실패했습니다.")
    return {
        "ok": True,
        "port": port,
        "message": f"Windows 방화벽에서 {port} 포트 허용 규칙을 제거했습니다.",
    }


# ---------------------------------------------------------------------------
# Pure-Python UPnP IGD Auto Port-Forwarding (TCP Only + Auto Cleanup)
# ---------------------------------------------------------------------------

def _ssdp_discover_igd(timeout: float = 2.5) -> Optional[str]:
    targets = [
        "urn:schemas-upnp-org:device:InternetGatewayDevice:1",
        "urn:schemas-upnp-org:device:InternetGatewayDevice:2",
        "urn:schemas-upnp-org:service:WANIPConnection:1",
        "urn:schemas-upnp-org:service:WANPPPConnection:1",
    ]
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sock.settimeout(timeout)
    try:
        for st in targets:
            msg = (
                "M-SEARCH * HTTP/1.1\r\n"
                "HOST: 239.255.255.250:1900\r\n"
                'MAN: "ssdp:discover"\r\n'
                "MX: 2\r\n"
                f"ST: {st}\r\n\r\n"
            ).encode("ascii")
            sock.sendto(msg, ("239.255.255.250", 1900))
        while True:
            try:
                data, _ = sock.recvfrom(4096)
            except socket.timeout:
                break
            text = data.decode("utf-8", errors="ignore")
            m = re.search(r"LOCATION:\s*(http[^\r\n]+)", text, re.I)
            if m:
                return m.group(1).strip()
    finally:
        sock.close()
    return None


async def _find_upnp_control_url() -> tuple[str, str]:
    location = await asyncio.to_thread(_ssdp_discover_igd)
    if not location:
        raise RuntimeError(
            "UPnP 지원 공유기를 찾지 못했습니다. 공유기에서 UPnP가 꺼져 있거나 미지원 모델입니다. 위의 Minekube Connect를 사용하거나 공유기에서 수동 포트포워딩을 설정해 주세요."
        )
    async with httpx.AsyncClient(timeout=5.0) as client:
        resp = await client.get(location)
        resp.raise_for_status()
        root = ET.fromstring(resp.text)

    wanted_services = (
        "urn:schemas-upnp-org:service:WANIPConnection:1",
        "urn:schemas-upnp-org:service:WANIPConnection:2",
        "urn:schemas-upnp-org:service:WANPPPConnection:1",
    )
    for elem in root.iter():
        if elem.tag.endswith("service"):
            stype = ""
            curl = ""
            for child in elem:
                if child.tag.endswith("serviceType"):
                    stype = (child.text or "").strip()
                elif child.tag.endswith("controlURL"):
                    curl = (child.text or "").strip()
            if stype in wanted_services and curl:
                full_url = urllib.parse.urljoin(location, curl)
                return full_url, stype

    raise RuntimeError("공유기에서 UPnP 포트포워딩 서비스(WANIPConnection)를 찾지 못했습니다.")


async def upnp_add_port_mapping(port: int, description: str = "MCServer Studio") -> dict[str, Any]:
    port = validate_port(port)
    control_url, service_type = await _find_upnp_control_url()
    local_ip = get_local_ip()
    proto = "TCP"

    async with httpx.AsyncClient(timeout=6.0) as client:
        last_status = 0
        for lease in (3600, 0):
            body = f"""<?xml version="1.0"?>
<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">
  <s:Body>
    <u:AddPortMapping xmlns:u="{service_type}">
      <NewRemoteHost></NewRemoteHost>
      <NewExternalPort>{port}</NewExternalPort>
      <NewProtocol>{proto}</NewProtocol>
      <NewInternalPort>{port}</NewInternalPort>
      <NewInternalClient>{local_ip}</NewInternalClient>
      <NewEnabled>1</NewEnabled>
      <NewPortMappingDescription>{description}</NewPortMappingDescription>
      <NewLeaseDuration>{lease}</NewLeaseDuration>
    </u:AddPortMapping>
  </s:Body>
</s:Envelope>"""
            headers = {
                "Content-Type": 'text/xml; charset="utf-8"',
                "SOAPACTION": f'"{service_type}#AddPortMapping"',
            }
            resp = await client.post(control_url, content=body.encode("utf-8"), headers=headers)
            last_status = resp.status_code
            if resp.status_code in (200, 201):
                break
        else:
            raise RuntimeError(f"공유기 UPnP 포트 개방 실패 ({proto} HTTP {last_status})")

    _ACTIVE_UPNP_PORTS.add(port)
    pub_ip = await get_public_ip()
    return {
        "ok": True,
        "port": port,
        "local_ip": local_ip,
        "public_ip": pub_ip,
        "protocols": [proto],
        "address": f"{pub_ip}:{port}" if pub_ip else f"{local_ip}:{port}",
        "message": f"UPnP로 {local_ip}:{port} (TCP 전용) 자동 포트포워딩을 등록했습니다! 앱 종료 시 자동으로 닫힙니다.",
    }


async def upnp_remove_port_mapping(port: int) -> dict[str, Any]:
    port = validate_port(port)
    control_url, service_type = await _find_upnp_control_url()
    async with httpx.AsyncClient(timeout=6.0) as client:
        for proto in ("TCP", "UDP"):
            body = f"""<?xml version="1.0"?>
<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">
  <s:Body>
    <u:DeletePortMapping xmlns:u="{service_type}">
      <NewRemoteHost></NewRemoteHost>
      <NewExternalPort>{port}</NewExternalPort>
      <NewProtocol>{proto}</NewProtocol>
    </u:DeletePortMapping>
  </s:Body>
</s:Envelope>"""
            headers = {
                "Content-Type": 'text/xml; charset="utf-8"',
                "SOAPACTION": f'"{service_type}#DeletePortMapping"',
            }
            await client.post(control_url, content=body.encode("utf-8"), headers=headers)
    _ACTIVE_UPNP_PORTS.discard(port)
    return {"ok": True, "port": port, "message": f"UPnP 포트포워딩 ({port})을 해제했습니다."}


async def cleanup_upnp_mappings() -> None:
    for port in list(_ACTIVE_UPNP_PORTS):
        try:
            await upnp_remove_port_mapping(port)
        except Exception:
            _ACTIVE_UPNP_PORTS.discard(port)


# ---------------------------------------------------------------------------
# Security Checklist & Combined Diagnostics
# ---------------------------------------------------------------------------

def get_security_checklist(server_dir: Path) -> dict[str, Any]:
    props = read_properties(server_dir)
    online_mode = props.get("online-mode", "true").lower() == "true"
    whitelist = props.get("white-list", "false").lower() == "true"
    enforce_wl = props.get("enforce-whitelist", "false").lower() == "true"
    rcon_enabled = props.get("enable-rcon", "false").lower() == "true"
    cmd_block = props.get("enable-command-block", "false").lower() == "true"

    checks = [
        {
            "id": "online_mode",
            "label": "정품 계정 인증 (online-mode)",
            "ok": online_mode,
            "severity": "danger" if not online_mode else "safe",
            "detail": (
                "정품 계정만 접속 가능합니다."
                if online_mode
                else "위험! 꺼져 있으면 누구나 OP 닉네임으로 위장 접속할 수 있습니다."
            ),
        },
        {
            "id": "whitelist",
            "label": "화이트리스트 (white-list)",
            "ok": whitelist,
            "severity": "warn" if not whitelist else "safe",
            "detail": (
                "허가된 플레이어만 접속할 수 있어 스캐너 봇 테러를 차단합니다."
                if whitelist
                else "권장! 외부에 서버를 열 때 꺼두면 자동 봇·외부인이 들어와 월드를 파괴할 수 있습니다."
            ),
        },
        {
            "id": "rcon",
            "label": "RCON 원격 제어 비활성화",
            "ok": not rcon_enabled,
            "severity": "warn" if rcon_enabled else "safe",
            "detail": (
                "RCON이 꺼져 있어 안전합니다."
                if not rcon_enabled
                else "RCON이 켜져 있습니다. RCON 포트(25575)는 절대 포트포워딩하지 마세요."
            ),
        },
        {
            "id": "command_block",
            "label": "커맨드 블록 제한",
            "ok": not cmd_block,
            "severity": "info" if cmd_block else "safe",
            "detail": (
                "커맨드 블록이 비활성화되어 있습니다."
                if not cmd_block
                else "커맨드 블록이 켜져 있습니다. 신뢰하는 OP에게만 권한을 부여하세요."
            ),
        },
    ]

    if not online_mode:
        overall = "danger"
    elif not whitelist or rcon_enabled:
        overall = "warn"
    else:
        overall = "safe"

    return {
        "overall": overall,
        "needs_quick_fix": (not online_mode) or (not whitelist) or (not enforce_wl),
        "checks": checks,
    }


async def get_network_diagnostics(port: int) -> dict[str, Any]:
    port = validate_port(port)
    local_ip = get_local_ip()
    gateway = await asyncio.to_thread(get_default_gateway)
    pub_ip = await get_public_ip()
    fw = await asyncio.to_thread(check_windows_firewall_rule, port)
    return {
        "local_ip": local_ip,
        "public_ip": pub_ip,
        "gateway_ip": gateway,
        "router_url": f"http://{gateway}" if gateway else "",
        "port": port,
        "firewall": fw,
        "active_upnp_ports": sorted(_ACTIVE_UPNP_PORTS),
    }
