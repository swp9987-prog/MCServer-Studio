"""Build a distributable Windows package (MCServerStudio.exe + release zip + SHA256SUMS)."""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ASSETS_DIR = ROOT / "assets"
ICON_PATH = ASSETS_DIR / "icon.ico"
VERSION_FILE = ROOT / "build" / "version_info.txt"
DIST_APP_DIR = ROOT / "dist" / "MCServerStudio"
VERSION = os.environ.get("APP_VERSION", "1.0.5").lstrip("v")
ZIP_PATH = ROOT / "dist" / f"MCServerStudio-v{VERSION}-win64.zip"
SHA256_PATH = ROOT / "dist" / "SHA256SUMS.txt"

USER_README = f"""============================================================
  MCServer Studio v{VERSION} — 마인크래프트 서버 구동기
============================================================

[1. 실행 방법 (차단 해제 안내 포함)]
1. 압축을 풀기 전에 받은 .zip 파일을 우클릭 -> [속성] -> 하단 [차단 해제] 체크 -> [적용]
   (이 과정을 먼저 하면 Windows SmartScreen 경고를 줄일 수 있습니다.)
2. 압축을 모두 푼 뒤, MCServerStudio.exe 를 더블 클릭하세요.
   (압축 파일 안에서 바로 실행하지 말고, 반드시 압축을 푼 폴더에서 실행하세요.)
3. 처음 실행 시 "Windows의 PC 보호(SmartScreen)" 파란 창이 뜨면:
   [추가 정보] -> [실행] 을 누르시면 정상 실행됩니다.
4. 마인크래프트 서버 실행에는 Java 21 이상이 필요합니다.
   Java가 없으면 앱 상단에 무료 다운로드 버튼이 자동으로 표시됩니다.

[2. 처음 서버 만들기 & 친구 초대하기 (3분 완성)]
① 왼쪽 상단 [＋ 새 서버 만들기] 클릭 -> Paper/Purpur 및 마인크래프트 버전 선택 -> 생성
② 상단 [외부 접속] 탭 이동
   - 보안 점검 카드에서 [원클릭 안전 설정] 클릭 (정품 인증 + 화이트리스트 자동 활성화)
   - [1. Minekube Connect] 에서 [Minekube 원클릭 설치] 클릭
   - (선택) 원하는 영문 주소 이름을 입력해 고정 주소 저장 (예: my-world.play.minekube.net)
③ [플레이어] 탭 -> 화이트리스트에 본인과 친구의 마인크래프트 닉네임 추가
   (본인 닉네임을 관리자(OP)에 추가하면 게임 내 명령어 사용 가능)
④ 상단 [▶ 시작] 클릭 -> 잠시 뒤 표시되는 xxx.play.minekube.net 주소를 복사해 친구에게 전달!
   * 공유기 포트포워딩 불필요 / 회원가입·카드 등록 불필요 / 친구들 별도 설치 불필요!

[3. 안전한 종료 및 백업]
- 서버를 끌 때는 창을 바로 닫지 말고 반드시 상단 [■ 정지] 버튼을 눌러 월드를 안전 저장하세요.
- [월드 백업] 탭에서 언제든 ZIP 백업을 만들고 원클릭으로 복원할 수 있습니다.
- 모든 서버/월드/백업 데이터는 이 폴더 안의 data\\ 폴더에 저장됩니다.

[4. 보안 & 투명성 안내]
- MCServer Studio는 100% 오픈소스이며 GitHub Actions에서 공개 빌드됩니다.
- 소스 코드: https://github.com/swp9987-prog/MCServer-Studio
- 백신 오탐으로 .exe가 차단되는 경우, Python 3.11+ 설치 후 소스 코드의 start.bat으로 실행할 수 있습니다.
"""


def _parse_version_tuple(ver: str) -> tuple[int, int, int, int]:
    parts = [int(x) for x in ver.split(".") if x.isdigit()]
    while len(parts) < 4:
        parts.append(0)
    return tuple(parts[:4])  # type: ignore[return-value]


def generate_version_file(dest: Path) -> None:
    """Write Windows PE VersionInfo metadata to improve AV/SmartScreen trust."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    v = _parse_version_tuple(VERSION)
    content = f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={v},
    prodvers={v},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo(
      [
        StringTable(
          '040904B0',
          [
            StringStruct('CompanyName', 'MCServer Studio (Open Source)'),
            StringStruct('FileDescription', 'MCServer Studio - Minecraft Paper/Purpur Server Launcher'),
            StringStruct('FileVersion', '{VERSION}'),
            StringStruct('InternalName', 'MCServerStudio'),
            StringStruct('LegalCopyright', 'Copyright (c) 2026 MCServer Studio Contributors'),
            StringStruct('OriginalFilename', 'MCServerStudio.exe'),
            StringStruct('ProductName', 'MCServer Studio'),
            StringStruct('ProductVersion', '{VERSION}')
          ]
        )
      ]
    ),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""
    dest.write_text(content, encoding="utf-8")
    print(f"Generated version info: {dest}")


def generate_app_icon(dest: Path) -> None:
    """Create a crisp multi-resolution emerald cube .ico icon."""
    from PIL import Image, ImageDraw

    dest.parent.mkdir(parents=True, exist_ok=True)
    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    draw.rounded_rectangle(
        [(12, 12), (244, 244)],
        radius=52,
        fill=(15, 23, 36, 255),
        outline=(52, 211, 153, 255),
        width=8,
    )

    top = [(128, 48), (206, 92), (128, 136), (50, 92)]
    left = [(50, 92), (128, 136), (128, 216), (50, 172)]
    right = [(206, 92), (128, 136), (128, 216), (206, 172)]

    draw.polygon(top, fill=(52, 211, 153, 255))
    draw.polygon(left, fill=(16, 185, 129, 255))
    draw.polygon(right, fill=(5, 150, 105, 255))

    edge_col = (167, 243, 208, 255)
    draw.line([top[0], top[1], top[2], top[3], top[0]], fill=edge_col, width=4)
    draw.line([(128, 136), (128, 216)], fill=edge_col, width=4)
    draw.line([(50, 92), (50, 172), (128, 216), (206, 172), (206, 92)], fill=edge_col, width=4)

    img.save(dest, format="ICO", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
    print(f"Generated icon: {dest}")


def build_executable() -> None:
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",
        "--name",
        "MCServerStudio",
        "--icon",
        str(ICON_PATH),
        "--version-file",
        str(VERSION_FILE),
        "--add-data",
        f"{ROOT / 'frontend'};frontend",
        "--add-data",
        f"{ROOT / 'backend' / 'patches'};backend/patches",
        "--collect-all",
        "webview",
        "--collect-all",
        "pythonnet",
        "--collect-all",
        "clr_loader",
        "--hidden-import",
        "uvicorn.logging",
        "--hidden-import",
        "uvicorn.loops.auto",
        "--hidden-import",
        "uvicorn.protocols.http.auto",
        "--hidden-import",
        "uvicorn.protocols.websockets.auto",
        "--hidden-import",
        "uvicorn.lifespan.on",
        "--hidden-import",
        "websockets.legacy",
        "--hidden-import",
        "websockets.legacy.server",
        str(ROOT / "run.py"),
    ]
    print("Running PyInstaller...")
    subprocess.check_call(cmd, cwd=str(ROOT))


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def package_release_zip() -> None:
    if not DIST_APP_DIR.exists():
        raise FileNotFoundError(f"빌드 출력 폴더가 없습니다: {DIST_APP_DIR}")

    leaked_data = DIST_APP_DIR / "data"
    if leaked_data.exists():
        shutil.rmtree(leaked_data)

    (DIST_APP_DIR / "사용방법.txt").write_text(USER_README, encoding="utf-8")

    if ZIP_PATH.exists():
        ZIP_PATH.unlink()

    print(f"Creating release zip: {ZIP_PATH}")
    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file_path in sorted(DIST_APP_DIR.rglob("*")):
            if file_path.is_file():
                arcname = Path("MCServerStudio") / file_path.relative_to(DIST_APP_DIR)
                zf.write(file_path, arcname)

    zip_hash = _sha256_file(ZIP_PATH)
    exe_hash = _sha256_file(DIST_APP_DIR / "MCServerStudio.exe")
    SHA256_PATH.write_text(
        f"{zip_hash}  {ZIP_PATH.name}\n{exe_hash}  MCServerStudio/MCServerStudio.exe\n",
        encoding="utf-8",
    )

    size_mb = ZIP_PATH.stat().st_size / (1024 * 1024)
    print(f"DONE! Release package ready: {ZIP_PATH} ({size_mb:.1f} MB)")
    print(f"SHA256 ({ZIP_PATH.name}): {zip_hash}")


def main() -> None:
    generate_app_icon(ICON_PATH)
    generate_version_file(VERSION_FILE)
    build_executable()
    package_release_zip()


if __name__ == "__main__":
    main()
