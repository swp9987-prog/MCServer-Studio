from __future__ import annotations

import argparse
import ctypes
import os
import socket
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from pathlib import Path

import uvicorn

from backend.config import DATA_DIR


def _configure_windowless_streams() -> None:
    """Prevent crashes in pythonw.exe / PyInstaller --windowed where stdout/stderr are None."""
    log_path = DATA_DIR / "launcher.log"
    if sys.stdout is None or sys.stderr is None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_file = open(log_path, "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = log_file
        if sys.stderr is None:
            sys.stderr = log_file


def _show_error_dialog(message: str) -> None:
    if os.name == "nt":
        try:
            ctypes.windll.user32.MessageBoxW(0, message, "MCServer Studio 오류", 0x10)
            return
        except Exception:
            pass
    print(message, file=sys.stderr)


def find_free_port(preferred: int = 18765) -> int:
    for port in (preferred, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue
    raise RuntimeError("사용 가능한 로컬 포트를 찾을 수 없습니다.")


def wait_for_server(url: str, timeout: float = 12.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.0) as r:
                if r.status == 200:
                    return True
        except Exception:
            time.sleep(0.15)
    return False


def _run() -> None:
    _configure_windowless_streams()

    from backend.app import app

    parser = argparse.ArgumentParser(description="MCServer Studio — 마인크래프트 서버 구동기")
    parser.add_argument("--web", action="store_true", help="데스크톱 창 대신 기본 웹 브라우저로 열기")
    parser.add_argument("--port", type=int, default=18765, help="로컬 서버 포트 (기본값: 18765)")
    parser.add_argument("--host", default="127.0.0.1", help="바인딩 호스트 (기본값: 127.0.0.1)")
    parser.add_argument("--self-test", action="store_true", help="패키징 동작 검증 후 자동 종료")
    args = parser.parse_args()

    port = find_free_port(args.port)
    url = f"http://127.0.0.1:{port}"

    # log_config=None avoids uvicorn calling sys.stdout.isatty() in pythonw.exe
    config = uvicorn.Config(
        app=app,
        host=args.host,
        port=port,
        log_config=None,
        log_level="warning",
        access_log=False,
        use_colors=False,
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    if not wait_for_server(f"{url}/api/system/info", timeout=12.0):
        raise RuntimeError("백엔드 서버 시작 시간이 초과되었습니다.")

    if args.self_test:
        try:
            with urllib.request.urlopen(f"{url}/", timeout=3.0) as r:
                assert r.status == 200
            with urllib.request.urlopen(f"{url}/api/system/info", timeout=3.0) as r:
                assert r.status == 200
            from webview.guilib import initialize as init_gui

            init_gui()
            (DATA_DIR / "selftest_ok.txt").write_text("OK\n", encoding="utf-8")
        finally:
            server.should_exit = True
            thread.join(timeout=8)
        return

    if args.web:
        print(f"MCServer Studio가 실행 중입니다: {url}")
        webbrowser.open(url)
        try:
            while thread.is_alive():
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
        finally:
            server.should_exit = True
            thread.join(timeout=10)
        return

    try:
        import webview

        webview.create_window(
            title="MCServer Studio — 마인크래프트 서버 구동기",
            url=url,
            width=1320,
            height=840,
            min_size=(1024, 680),
            background_color="#0b0f17",
        )
        webview.start(debug=False)
    except Exception as exc:
        print(f"데스크톱 창 실행 실패({exc}) — 브라우저 모드로 전환합니다: {url}")
        webbrowser.open(url)
        try:
            while thread.is_alive():
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
    finally:
        server.should_exit = True
        thread.join(timeout=15)


def main() -> None:
    try:
        _run()
    except Exception:
        tb = traceback.format_exc()
        log_path = DATA_DIR / "launcher.log"
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(f"\n--- Startup Error ({time.strftime('%Y-%m-%d %H:%M:%S')}) ---\n{tb}\n")
        except Exception:
            pass
        _show_error_dialog(
            f"MCServer Studio 실행 중 오류가 발생했습니다.\n\n로그 파일: {log_path}\n\n{tb.splitlines()[-1]}"
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
