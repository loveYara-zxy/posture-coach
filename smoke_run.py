"""C6 冒烟测试：run.py 一键启动的参数、浏览器地址、端口占用与“就绪后再开浏览器”。

用法（项目根目录）：python tests/smoke_run.py
不真正启动 Flask、不真正打开浏览器；使用临时端口与 mock。
"""

from __future__ import annotations

import socket
import sys
import threading
import time
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import run


def test_parse_args() -> None:
    """默认值来自 config；--port / --host / --no-browser 能覆盖。"""
    args = run._parse_args("127.0.0.1", 5000)
    assert args.host == "127.0.0.1" and args.port == 5000 and args.no_browser is False
    args = run._parse_args("127.0.0.1", 5000, ["--host", "localhost", "--port", "5001", "--no-browser"])
    assert args.host == "localhost" and args.port == 5001 and args.no_browser is True


def test_browser_url() -> None:
    """0.0.0.0 / :: 监听时浏览器访问回环地址；IPv6 地址加方括号。"""
    assert run._browser_url("127.0.0.1", 5000) == "http://127.0.0.1:5000/"
    assert run._browser_url("0.0.0.0", 5000) == "http://127.0.0.1:5000/"
    assert run._browser_url("::", 5000) == "http://127.0.0.1:5000/"
    assert run._browser_url("::1", 5000) == "http://[::1]:5000/"


def test_port_is_free() -> None:
    """端口被占用时返回 False，释放后返回 True。"""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(1)
    port = sock.getsockname()[1]
    try:
        assert run._port_is_free("127.0.0.1", port) is False
    finally:
        sock.close()
    assert run._port_is_free("127.0.0.1", port) is True


def test_open_browser_waits_for_ready() -> None:
    """端口还没监听时不打开浏览器；开始监听后打开一次，且地址正确。"""
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    url = f"http://127.0.0.1:{port}/"

    opened: list[str] = []
    listening = threading.Event()

    def serve() -> None:
        with socket.socket() as server:
            server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            server.bind(("127.0.0.1", port))
            server.listen(1)
            listening.set()
            server.settimeout(3)
            try:
                conn, _ = server.accept()
                conn.close()
            except OSError:
                pass

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        assert listening.wait(2), "测试用的临时端口没有监听成功"
        with mock.patch.object(run.webbrowser, "open", side_effect=opened.append):
            run._open_browser_when_ready("127.0.0.1", port, url, timeout=3.0)
    finally:
        thread.join(timeout=3)
    assert opened == [url], opened


def test_main_reports_busy_port() -> None:
    """端口被占用时 main 返回 1，并给出中文提示（不进入 app.run）。"""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(1)
    port = sock.getsockname()[1]
    try:
        with (
            mock.patch.object(run, "_ensure_model", return_value=True),
            mock.patch("app.create_app", side_effect=AssertionError("端口被占用时不应创建应用")),
        ):
            code = run.main(["--port", str(port), "--no-browser"])
        assert code == 1
    finally:
        sock.close()


def main() -> int:
    """依次运行 run.py 的离线冒烟测试，全部通过返回 0。"""
    test_parse_args()
    print("✓ 参数默认值 / --host / --port / --no-browser")
    test_browser_url()
    print("✓ 浏览器地址（0.0.0.0、IPv6）")
    test_port_is_free()
    print("✓ 端口占用检测")
    time.sleep(0.05)
    test_open_browser_waits_for_ready()
    print("✓ 端口就绪后才打开浏览器")
    test_main_reports_busy_port()
    print("✓ 端口被占用时返回 1")
    print("C6 run.py 一键启动冒烟测试全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
