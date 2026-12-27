from __future__ import annotations

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field


class CreateServerRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)
    software: Literal["paper", "purpur"] = "paper"
    mc_version: str = Field(..., min_length=1, max_length=32)
    ram_mb: int = Field(default=4096, ge=512, le=65536)
    port: int = Field(default=25565, ge=1024, le=65535)
    motd: str = Field(default="A Minecraft Server - MCServer Studio", max_length=200)
    use_aikar_flags: bool = True
    accept_eula: bool = True
    java_path: Optional[str] = None
    auto_backup_minutes: int = Field(default=0, ge=0, le=1440)


class UpdateServerConfigRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=60)
    ram_mb: Optional[int] = Field(default=None, ge=512, le=65536)
    use_aikar_flags: Optional[bool] = None
    java_path: Optional[str] = None
    custom_jvm_args: Optional[str] = None
    auto_backup_minutes: Optional[int] = Field(default=None, ge=0, le=1440)


class ChangeVersionRequest(BaseModel):
    software: Literal["paper", "purpur"] = "paper"
    mc_version: str = Field(..., min_length=1, max_length=32)


class CommandRequest(BaseModel):
    command: str = Field(..., min_length=1, max_length=1000)


class PropertiesUpdateRequest(BaseModel):
    properties: dict[str, str]


class PropertiesRawRequest(BaseModel):
    content: str


class PlayerActionRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    action: Literal["op", "deop", "whitelist_add", "whitelist_remove", "kick", "ban", "pardon", "gamemode"]
    reason: Optional[str] = ""
    gamemode: Optional[Literal["survival", "creative", "adventure", "spectator"]] = None


class ModrinthInstallRequest(BaseModel):
    project_id: str
    version_id: Optional[str] = None


class BackupCreateRequest(BaseModel):
    note: str = Field(default="", max_length=120)


# Curated Korean schema for server.properties GUI editor
PROPERTY_SCHEMA: list[dict[str, Any]] = [
    # 기본 정보
    {
        "key": "motd",
        "label": "서버 설명 (MOTD)",
        "category": "basic",
        "type": "text",
        "default": "A Minecraft Server",
        "description": "멀티플레이어 서버 목록에 표시되는 안내 문구입니다.",
    },
    {
        "key": "server-port",
        "label": "서버 포트",
        "category": "basic",
        "type": "number",
        "min": 1024,
        "max": 65535,
        "default": "25565",
        "description": "마인크래프트 접속 포트입니다. 기본값은 25565입니다.",
    },
    {
        "key": "max-players",
        "label": "최대 동시 접속자 수",
        "category": "basic",
        "type": "number",
        "min": 1,
        "max": 500,
        "default": "20",
        "description": "서버에 동시에 접속할 수 있는 최대 인원입니다.",
    },
    {
        "key": "difficulty",
        "label": "난이도",
        "category": "basic",
        "type": "select",
        "options": [
            {"value": "peaceful", "label": "평화로움 (Peaceful)"},
            {"value": "easy", "label": "쉬움 (Easy)"},
            {"value": "normal", "label": "보통 (Normal)"},
            {"value": "hard", "label": "어려움 (Hard)"},
        ],
        "default": "easy",
        "description": "몬스터의 공격력, 허기, 체력 회복 등에 영향을 줍니다.",
    },
    {
        "key": "gamemode",
        "label": "기본 게임모드",
        "category": "basic",
        "type": "select",
        "options": [
            {"value": "survival", "label": "서바이벌 (Survival)"},
            {"value": "creative", "label": "크리에이티브 (Creative)"},
            {"value": "adventure", "label": "모험 (Adventure)"},
            {"value": "spectator", "label": "관전자 (Spectator)"},
        ],
        "default": "survival",
        "description": "처음 접속하는 플레이어에게 부여되는 기본 게임모드입니다.",
    },
    {
        "key": "force-gamemode",
        "label": "접속 시 게임모드 강제",
        "category": "basic",
        "type": "boolean",
        "default": "false",
        "description": "활성화하면 플레이어가 접속할 때마다 기본 게임모드로 전환됩니다.",
    },
    {
        "key": "hardcore",
        "label": "하드코어 모드",
        "category": "basic",
        "type": "boolean",
        "default": "false",
        "description": "사망 시 관전 모드로 전환되는 하드코어 규칙을 적용합니다.",
    },
    # 월드 & 게임플레이
    {
        "key": "level-name",
        "label": "월드 폴더 이름",
        "category": "world",
        "type": "text",
        "default": "world",
        "description": "월드 데이터가 저장되는 폴더 이름입니다.",
    },
    {
        "key": "level-seed",
        "label": "월드 시드 (Seed)",
        "category": "world",
        "type": "text",
        "default": "",
        "description": "새 월드를 생성할 때 사용할 지형 시드입니다. 비워두면 랜덤 생성됩니다.",
    },
    {
        "key": "pvp",
        "label": "플레이어 간 전투 (PvP)",
        "category": "world",
        "type": "boolean",
        "default": "true",
        "description": "플레이어가 서로를 공격할 수 있는지 설정합니다.",
    },
    {
        "key": "spawn-monsters",
        "label": "몬스터 스폰",
        "category": "world",
        "type": "boolean",
        "default": "true",
        "description": "좀비, 크리퍼 등 적대적 몬스터의 생성 여부입니다.",
    },
    {
        "key": "spawn-animals",
        "label": "동물 스폰",
        "category": "world",
        "type": "boolean",
        "default": "true",
        "description": "소, 돼지, 양 등 우호적 동물의 생성 여부입니다.",
    },
    {
        "key": "spawn-npcs",
        "label": "주민(NPC) 스폰",
        "category": "world",
        "type": "boolean",
        "default": "true",
        "description": "마을 주민의 생성 여부입니다.",
    },
    {
        "key": "allow-nether",
        "label": "네더(지옥) 허용",
        "category": "world",
        "type": "boolean",
        "default": "true",
        "description": "플레이어가 네더 포탈로 이동할 수 있는지 설정합니다.",
    },
    {
        "key": "allow-flight",
        "label": "비행 허용",
        "category": "world",
        "type": "boolean",
        "default": "false",
        "description": "모드/플러그인 비행 사용 시 서바이벌 킥을 방지하려면 켜세요.",
    },
    {
        "key": "enable-command-block",
        "label": "커맨드 블록 허용",
        "category": "world",
        "type": "boolean",
        "default": "false",
        "description": "커맨드 블록의 명령어 실행을 허용합니다.",
    },
    {
        "key": "view-distance",
        "label": "시야 거리 (청크)",
        "category": "world",
        "type": "number",
        "min": 3,
        "max": 32,
        "default": "10",
        "description": "플레이어에게 전송되는 청크 반경입니다. 높을수록 램/CPU를 더 사용합니다.",
    },
    {
        "key": "simulation-distance",
        "label": "시뮬레이션 거리 (청크)",
        "category": "world",
        "type": "number",
        "min": 3,
        "max": 32,
        "default": "10",
        "description": "엔티티와 레드스톤이 실제로 동작하는 청크 반경입니다.",
    },
    # 보안 & 접속
    {
        "key": "online-mode",
        "label": "정품 계정 인증 (Online Mode)",
        "category": "security",
        "type": "boolean",
        "default": "true",
        "description": "Mojang 정품 계정만 접속을 허용합니다. 보안상 켜두는 것을 권장합니다.",
    },
    {
        "key": "white-list",
        "label": "화이트리스트 사용",
        "category": "security",
        "type": "boolean",
        "default": "false",
        "description": "화이트리스트에 등록된 플레이어만 서버에 접속할 수 있습니다.",
    },
    {
        "key": "enforce-whitelist",
        "label": "화이트리스트 즉시 강제",
        "category": "security",
        "type": "boolean",
        "default": "false",
        "description": "화이트리스트에서 제거된 접속 중인 플레이어를 즉시 퇴장시킵니다.",
    },
    {
        "key": "spawn-protection",
        "label": "스폰 지점 보호 반경",
        "category": "security",
        "type": "number",
        "min": 0,
        "max": 256,
        "default": "16",
        "description": "OP가 아닌 유저가 블록을 수정할 수 없는 스폰 반경(블록)입니다. 0이면 해제됩니다.",
    },
    {
        "key": "player-idle-timeout",
        "label": "잠수 자동 퇴장 (분)",
        "category": "security",
        "type": "number",
        "min": 0,
        "max": 1440,
        "default": "0",
        "description": "지정 시간(분) 동안 움직임이 없으면 자동 퇴장시킵니다. 0이면 비활성화됩니다.",
    },
    {
        "key": "resource-pack",
        "label": "서버 리소스팩 URL",
        "category": "security",
        "type": "text",
        "default": "",
        "description": "접속 시 플레이어에게 제안할 리소스팩 직접 다운로드 주소입니다.",
    },
    {
        "key": "require-resource-pack",
        "label": "리소스팩 적용 필수",
        "category": "security",
        "type": "boolean",
        "default": "false",
        "description": "리소스팩을 거부한 플레이어의 접속을 차단합니다.",
    },
]

PROPERTY_CATEGORIES = [
    {"id": "basic", "label": "기본 정보"},
    {"id": "world", "label": "월드 & 게임플레이"},
    {"id": "security", "label": "보안 & 접속"},
]
