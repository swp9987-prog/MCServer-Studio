# MCServer Studio — 유저 친화적 마인크래프트 서버 구동기

검은 콘솔 창과 복잡한 설정 파일 없이 **Paper / Purpur** 마인크래프트 서버를 클릭 몇 번으로 생성하고 운영할 수 있는 Windows 데스크톱 앱입니다.

## 주요 기능

- **원클릭 서버 생성 마법사**: Paper (Fill v3) / Purpur (v2) 최신 버전 자동 조회·다운로드, EULA 자동 동의, 메모리(RAM) 슬라이더, Aikar's JVM 최적화 플래그 자동 적용
- **실시간 콘솔 & 리소스 모니터**: WebSocket 기반 실시간 컬러 로그, 로그 검색, 명령어 히스토리(`↑`/`↓`), 빠른 명령어 버튼, CPU·RAM 실시간 그래프
- **한글 GUI `server.properties` 편집기**: 카테고리별 정리, 토글/드롭다운/검색, 원문 편집 모드 지원
- **플레이어 관리**: 실시간 접속자 목록, 원클릭 OP 부여/해제, 게임모드 변경, 화이트리스트 관리, 킥/밴
- **플러그인 & Modrinth 스토어**: `.jar` 드래그&드롭 업로드, 켜기/끄기 토글, Modrinth 플러그인 검색 & 원클릭 설치
- **월드 백업 & 복원**: 오버월드·네더·엔드 일괄 ZIP 백업, 예약 자동 백업, 원클릭 복원 및 다운로드
- **외부 접속 (포트포워딩 없는 무설치 연결 & 도우미)**:
  - **Minekube Connect 원클릭 연동** (공유기 설정·회원가입·친구 설치 불필요, ~33ms 아시아 엣지, 고정 주소 설정 및 자동 감지)
  - **UPnP 자동 포트포워딩** (TCP 전용, 앱 종료 시 자동 해제)
  - **Windows 방화벽 원클릭 TCP 허용/제거 & 공유기 관리자 주소 안내**
  - **외부 공개 전 실시간 보안 점검** (정품 인증 · 화이트리스트 · RCON 체크 & 원클릭 안전 설정)
  - **내장 「처음 사용법 가이드」 모달** (초보자도 4단계로 바로 시작 가능)

## 실행 방법

1. **`start.bat`** 더블 클릭 (독립 데스크톱 창으로 실행)
2. 또는 터미널에서 직접 실행:
   ```powershell
   .\.venv\Scripts\python.exe run.py
   ```
3. 브라우저 모드로 실행하고 싶을 때:
   ```powershell
   .\.venv\Scripts\python.exe run.py --web
   ```

## 배포용 `.exe` / `.zip` 패키지 빌드

Python이 설치되지 않은 다른 Windows PC에서도 바로 실행할 수 있는 배포 패키지를 한 번에 생성합니다:

```powershell
.\.venv\Scripts\python.exe build_exe.py
```

빌드 완료 후 아래 파일이 생성됩니다:
- `dist\MCServerStudio\MCServerStudio.exe` — 정식 Windows 버전 메타데이터가 포함된 단독 앱 폴더
- `dist\MCServerStudio-v1.0.3-win64.zip` — 배포용 압축 파일 (약 18.5MB)
- `dist\SHA256SUMS.txt` — 파일 무결성 검증용 SHA-256 체크섬

> **Windows에서 `.exe` 실행이 차단될 때 (SmartScreen / 백신 오탐 안내)**
> 1. 다운로드한 `.zip` 파일을 **압축 풀기 전에 우클릭 → 속성 → 하단 `차단 해제` 체크 → 확인** 후 압축을 풀어주세요.
> 2. **"Windows의 PC 보호"** 파란 창이 뜨면 **`추가 정보` → `실행`**을 클릭하세요.
> 3. 모든 공식 릴리즈는 [GitHub Actions](.github/workflows/release.yml)에서 공개 소스 코드로 투명하게 자동 빌드되며, `SHA256SUMS.txt`로 변조 여부를 검증할 수 있습니다.
> 4. 백신 오탐으로 `.exe` 실행이 계속 막히는 환경이라면 Python 3.11+ 설치 후 소스 코드의 `start.bat`으로 오탐 없이 바로 실행할 수 있습니다.
