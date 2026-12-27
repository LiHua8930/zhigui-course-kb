"""知轨 · 课程知识库 桌面版。

双击打包后的 exe 即可运行：后台拉起本机服务，并打开一个独立的原生应用窗口
（基于系统 WebView2 内嵌界面），不再调用系统浏览器，也不会出现黑色命令行窗口。
关闭窗口即退出并停止后台服务。

若运行环境缺少 WebView2，会自动退回「系统浏览器 + 原生提示框」模式，功能不受影响。

数据默认写入 ``%LOCALAPPDATA%\\ZhiGui``（可用环境变量 ``CKB_HOME`` 指定）。
"""
from __future__ import annotations

import os
import socket
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from pathlib import Path

if not getattr(sys, "frozen", False):
    ROOT = Path(__file__).resolve().parent
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

LOG_NAME = "desktop.log"


def log(message: str) -> None:
    """把关键步骤和异常写入 %LOCALAPPDATA%\\ZhiGui\\desktop.log，便于排查启动问题。"""
    try:
        home = Path(os.environ.get("CKB_HOME") or (Path(os.environ.get("LOCALAPPDATA", Path.home())) / "ZhiGui"))
        home.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(home / LOG_NAME, "a", encoding="utf-8") as handle:
            handle.write(f"[{stamp}] {message}\n")
    except Exception:
        pass



def free_port(preferred: int = 8018, span: int = 40) -> int:
    """在 preferred 起的一段区间内寻找可用端口。"""
    for port in range(preferred, preferred + span):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    return preferred


def silence_std_streams() -> None:
    """窗口模式下 stdout/stderr 为 None，统一兜底，避免 print 报错。"""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def start_server(port: int) -> None:
    """在后台线程中启动 FastAPI 服务。"""
    from app.main import app
    import uvicorn

    thread = threading.Thread(
        target=lambda: uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning"),
        daemon=True,
    )
    thread.start()


def wait_ready(health_url: str, timeout: float = 30.0) -> bool:
    """轮询健康接口，确认服务已经可以接收请求。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(health_url, timeout=1) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            pass
        time.sleep(0.25)
    return False


def open_native_window(url: str) -> None:
    """用系统 WebView2 打开独立应用窗口，阻塞到窗口关闭。"""
    import webview

    log(f"pywebview {getattr(webview, '__version__', '?')} import ok")

    window = webview.create_window(
        "知轨 · 课程知识库",
        url,
        width=1280,
        height=860,
        min_size=(960, 640),
    )

    log(f"create_window -> {type(window).__name__}; windows={len(webview.windows)}")

    webview.start()

    log(f"webview.start returned; windows={len(webview.windows)}")


def open_browser_fallback(url: str, home: str, port: int) -> None:
    """无 WebView2 时的兜底：系统浏览器 + 原生消息框。"""
    import ctypes

    mb_okcancel = 0x00000001
    mb_iconinfo = 0x00000040
    idok = 1

    text = (
        "知轨 · 通用课程知识库 已启动\n\n"
        f"访问地址：{url}\n"
        f"数据目录：{home}\n"
        f"端口：{port}\n\n"
        "点击「确定」打开界面；点击「取消」停止服务并退出。"
    )
    webbrowser.open(url)
    while True:
        result = ctypes.windll.user32.MessageBoxW(
            0, text, "知轨 · 课程知识库", mb_okcancel | mb_iconinfo
        )
        if result == idok:
            webbrowser.open(url)
        else:
            break


def main() -> None:
    silence_std_streams()

    port = int(os.environ.get("CKB_PORT") or 0) or free_port()
    home = os.environ.get("CKB_HOME") or (
        str(Path(os.environ.get("LOCALAPPDATA", Path.home())) / "ZhiGui")
    )
    os.environ.setdefault("CKB_HOME", home)
    url = f"http://127.0.0.1:{port}/?course=physics"

    log(f"start port={port} home={home} frozen={getattr(sys, 'frozen', False)}")

    start_server(port)

    ready = wait_ready(f"http://127.0.0.1:{port}/api/health")
    log(f"wait_ready -> {ready}")

    if not ready:
        log("server not ready, using browser fallback")
        open_browser_fallback(url, home, port)
        return

    try:
        open_native_window(url)
    except Exception:
        log("native window failed:\n" + traceback.format_exc())
        open_browser_fallback(url, home, port)

    log("exit")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log("fatal:\n" + traceback.format_exc())
        raise
