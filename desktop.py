"""知轨 · 课程知识库 桌面版启动器。

双击打包后的 exe 即可：在本机拉起服务并自动打开浏览器，关闭窗口即停止服务。
数据默认写入 ``%LOCALAPPDATA%\\ZhiGui``（可用环境变量 ``CKB_HOME`` 指定）。
"""
from __future__ import annotations

import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

if not getattr(sys, "frozen", False):
    ROOT = Path(__file__).resolve().parent
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))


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


def main() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:
        pass

    port = int(os.environ.get("CKB_PORT") or 0) or free_port()
    home = os.environ.get("CKB_HOME") or (
        str(Path(os.environ.get("LOCALAPPDATA", Path.home())) / "ZhiGui")
    )
    os.environ.setdefault("CKB_HOME", home)
    url = f"http://127.0.0.1:{port}/?course=physics"

    print("=" * 58)
    print("   知轨 · 通用课程知识库（桌面版）")
    print("=" * 58)
    print(f"   访问地址：{url}")
    print(f"   数据目录：{home}")
    print("   浏览器将自动打开；未打开请手动访问上面的地址。")
    print("   关闭本窗口即可停止服务。")
    print("=" * 58)

    from app.main import app
    import uvicorn

    def open_browser() -> None:
        time.sleep(1.2)
        try:
            webbrowser.open(url)
        except Exception:
            pass

    threading.Thread(target=open_browser, daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
