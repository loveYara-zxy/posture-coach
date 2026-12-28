"""C1：下载姿态模型 pose_landmarker_lite.task 到 models/ 目录。

用法（项目根目录，激活虚拟环境后）：
    python scripts/fetch_model.py            # 已存在则跳过，不存在则下载
    python scripts/fetch_model.py --force    # 强制重新下载

说明：
- 模型文件约 5.5 MB，不纳入 git（models/ 已在 .gitignore 中）。
- 每次下载后按 Content-Length 与 SHA-256 校验完整性；网络中断留下的残缺文件会被删除并自动重试。
- 下载使用标准库 urllib，会自动读取环境变量 HTTPS_PROXY / HTTP_PROXY；
  若网络需要代理，请先设置（例如 PowerShell：$env:HTTPS_PROXY="http://127.0.0.1:7890"）。
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

# 允许直接 `python scripts/fetch_model.py` 运行时找到 app 包
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import config

MODEL_URL: str = (
    "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
    "pose_landmarker_lite/float16/1/pose_landmarker_lite.task"
)
MIN_VALID_BYTES: int = 1_000_000  # 小于 1 MB 视为下载不完整（正常约 5.5 MB）
# 官方 float16/1 模型的完整大小与 SHA-256（2026-12-22 实测下载），用于识别网络中断留下的残缺文件
EXPECTED_MODEL_BYTES: int = 5_777_746
EXPECTED_MODEL_SHA256: str = "59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a"
# 一次下载可能因网络抖动提前断开：校验不完整时自动重试
DOWNLOAD_ATTEMPTS: int = 3
DOWNLOAD_RETRY_DELAY_SECONDS: float = 1.5


def _sha256_of(path: Path) -> str:
    """分块计算文件的 SHA-256 十六进制摘要。"""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _model_problem(path: Path, url: str) -> str | None:
    """检查模型文件是否完整；完整返回 None，否则返回中文原因。"""
    if not path.is_file():
        return "文件不存在"
    size = path.stat().st_size
    if url == MODEL_URL:
        if size != EXPECTED_MODEL_BYTES:
            return f"文件大小 {size} 字节，应为 {EXPECTED_MODEL_BYTES} 字节"
        if _sha256_of(path) != EXPECTED_MODEL_SHA256:
            return "SHA-256 校验值不符，文件可能已损坏"
    elif size < MIN_VALID_BYTES:
        return f"文件大小 {size} 字节，不足 {MIN_VALID_BYTES} 字节"
    return None


def _download_once(url: str, tmp: Path) -> None:
    """尝试下载一次模型到 tmp 并校验完整性；失败时清掉 tmp 并抛出 RuntimeError。"""
    request = urllib.request.Request(url, headers={"User-Agent": "posture-coach-fetch-model/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response, open(tmp, "wb") as fh:
            declared = response.headers.get("Content-Length")
            expected_total = int(declared) if declared and str(declared).isdigit() else None
            received = 0
            while True:
                chunk = response.read(64 * 1024)
                if not chunk:
                    break
                fh.write(chunk)
                received += len(chunk)
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as exc:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(
            f"模型下载失败：{exc}。请检查网络；如需代理请先设置 HTTPS_PROXY 环境变量后重试。"
        ) from exc
    except Exception:
        tmp.unlink(missing_ok=True)
        raise

    size = tmp.stat().st_size
    # 网络中断时 response.read() 可能只是提前返回空，不会抛异常，所以必须自己核对收到的字节数
    if expected_total is not None and received != expected_total:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"模型下载不完整（收到 {received} / {expected_total} 字节）")
    if url == MODEL_URL and (
        size != EXPECTED_MODEL_BYTES or _sha256_of(tmp) != EXPECTED_MODEL_SHA256
    ):
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"下载的模型校验失败（{size} 字节）")
    if size < MIN_VALID_BYTES:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"下载的文件不完整（仅 {size} 字节）")


def download_model(
    dest: Path | None = None,
    force: bool = False,
    url: str = MODEL_URL,
) -> Path:
    """下载模型文件到指定路径；目标已存在且校验完整时跳过。

    参数:
        dest: 目标文件路径，默认 config.MODEL_PATH（models/pose_landmarker_lite.task）。
        force: 为 True 时即使文件已存在也重新下载。
        url: 模型下载地址。
    返回:
        下载完成（或已存在）的模型文件路径。
    异常:
        RuntimeError: 网络错误、下载内容不完整或校验失败时抛出，附带中文原因。
    """
    target = config.MODEL_PATH if dest is None else Path(dest)
    if not force:
        problem = _model_problem(target, url)
        if problem is None:
            print(f"模型已存在，跳过下载：{target}")
            return target
        if target.is_file():
            print(f"已有模型文件不完整（{problem}），将重新下载：{target}")

    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".part")
    print(f"正在下载模型：{url}")
    last_error: RuntimeError | None = None
    for attempt in range(1, DOWNLOAD_ATTEMPTS + 1):
        try:
            _download_once(url, tmp)
            last_error = None
            break
        except RuntimeError as exc:
            last_error = exc
            if attempt < DOWNLOAD_ATTEMPTS:
                print(f"第 {attempt} 次下载未完成：{exc}；{DOWNLOAD_RETRY_DELAY_SECONDS:g} 秒后重试…")
                time.sleep(DOWNLOAD_RETRY_DELAY_SECONDS)
    if last_error is not None:
        raise RuntimeError(
            f"{last_error}（已尝试 {DOWNLOAD_ATTEMPTS} 次仍失败，残缺文件已删除，请检查网络后重新运行脚本）"
        ) from last_error

    size = tmp.stat().st_size
    tmp.replace(target)
    print(f"下载完成：{target}（{size / 1024 / 1024:.1f} MB）")
    return target


def main() -> int:
    """命令行入口：解析参数并下载模型，失败返回非 0 退出码。"""
    parser = argparse.ArgumentParser(description="下载 pose_landmarker_lite.task 姿态模型")
    parser.add_argument("--force", action="store_true", help="文件已存在时也强制重新下载")
    parser.add_argument("--output", type=Path, default=None, help="自定义保存路径（默认 models/pose_landmarker_lite.task）")
    args = parser.parse_args()
    try:
        download_model(dest=args.output, force=args.force)
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
