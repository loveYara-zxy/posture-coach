"""「坐正」一键启动入口。

在项目根目录执行：``.venv\\Scripts\\python run.py``。
脚本会自动确认依赖、检查/下载模型（约 5.5 MB）、启动本地服务并打开浏览器。
不想自动打开浏览器可加 ``--no-browser``；换端口可加 ``--port 5001``。
"""

from __future__ import annotations

import argparse
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path


def _parse_args(default_host: str, default_port: int, argv: list[str] | None = None) -> argparse.Namespace:
    """解析启动参数；默认值取自 app/config.py 的 HOST / PORT。"""
    parser = argparse.ArgumentParser(description="「坐正」体态健康助手 · 一键启动")
    parser.add_argument(
        "--host", default=default_host, help=f"监听地址（默认 {default_host}，仅本机可访问）"
    )
    parser.add_argument(
        "--port", type=int, default=default_port, help=f"监听端口（默认 {default_port}）"
    )
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    return parser.parse_args(argv)


def _connect_host(host: str) -> str:
    """把监听地址换成本机可连接的地址（0.0.0.0 / :: 换成回环地址）。"""
    if host in ("0.0.0.0", "::", ""):
        return "127.0.0.1"
    return host


def _browser_url(host: str, port: int) -> str:
    """把监听地址转成浏览器可访问的 URL。"""
    host = _connect_host(host)
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"http://{host}:{port}/"


def _port_is_free(host: str, port: int) -> bool:
    """试绑一次 host:port，判断端口是否被占用。"""
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    probe_host = host or "0.0.0.0"
    with socket.socket(family, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((probe_host, port))
        except OSError:
            return False
    return True


def _ensure_model(model_path: Path) -> bool:
    """确保模型文件存在且完整；缺失或不完整时自动调用下载脚本的逻辑。"""
    from scripts.fetch_model import download_model

    try:
        download_model(dest=model_path)
    except RuntimeError as exc:
        print(f"\n模型准备失败：{exc}", file=sys.stderr)
        print("请检查网络后重试；也可手动运行：", file=sys.stderr)
        print(r"  .venv\Scripts\python scripts\fetch_model.py --force", file=sys.stderr)
        return False
    return True


def _open_browser_when_ready(host: str, port: int, url: str, timeout: float = 30.0) -> None:
    """轮询本地端口，等服务真正在监听后再用系统默认浏览器打开页面。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((_connect_host(host), port), timeout=0.5):
                pass
        except OSError:
            time.sleep(0.2)
            continue
        webbrowser.open(url)
        return


def main(argv: list[str] | None = None) -> int:
    """一键启动：导入依赖 → 检查端口 → 确认模型 → 启动 Flask → 打开浏览器。"""
    try:
        from app import config, create_app
    except ModuleNotFoundError as exc:
        print(f"缺少依赖：{exc.name}。还没有安装项目依赖。", file=sys.stderr)
        print("请在项目根目录执行：", file=sys.stderr)
        print(r"  .venv\Scripts\python -m pip install -r requirements.txt", file=sys.stderr)
        return 1

    args = _parse_args(config.HOST, config.PORT, argv)
    if not _port_is_free(args.host, args.port):
        print(
            f"端口 {args.port} 已被占用。请关闭占用它的程序，或换个端口：python run.py --port 5001",
            file=sys.stderr,
        )
        return 1
    if not _ensure_model(config.MODEL_PATH):
        return 1

    url = _browser_url(args.host, args.port)
    print("「坐正」体态健康助手")
    print(f"服务地址：{url}")
    print("提示：首次使用请允许浏览器访问摄像头；按 Ctrl+C 结束服务。", flush=True)

    app = create_app()
    if not args.no_browser:
        threading.Thread(
            target=_open_browser_when_ready,
            args=(args.host, args.port, url),
            daemon=True,
        ).start()
    try:
        app.run(host=args.host, port=args.port, threaded=True, debug=False)
    except OSError as exc:
        print(f"服务启动失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
