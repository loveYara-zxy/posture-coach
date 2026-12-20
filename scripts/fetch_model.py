"""C1：下载姿态模型 pose_landmarker_lite.task 到 models/ 目录。

用法（项目根目录，激活虚拟环境后）：
    python scripts/fetch_model.py            # 已存在则跳过，不存在则下载
    python scripts/fetch_model.py --force    # 强制重新下载

说明：
- 模型文件约 5.5 MB，不纳入 git（models/ 已在 .gitignore 中）。
- 下载使用标准库 urllib，会自动读取环境变量 HTTPS_PROXY / HTTP_PROXY；
  若网络需要代理，请先设置（例如 PowerShell：$env:HTTPS_PROXY="http://127.0.0.1:7890"）。
"""

from __future__ import annotations

import argparse
import sys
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


def download_model(
    dest: Path | None = None,
    force: bool = False,
    url: str = MODEL_URL,
) -> Path:
    """下载模型文件到指定路径；目标已存在且大小正常时跳过。

    参数:
        dest: 目标文件路径，默认 config.MODEL_PATH（models/pose_landmarker_lite.task）。
        force: 为 True 时即使文件已存在也重新下载。
        url: 模型下载地址。
    返回:
        下载完成（或已存在）的模型文件路径。
    异常:
        RuntimeError: 网络错误或下载内容不完整时抛出，附带中文原因。
    """
    target = config.MODEL_PATH if dest is None else Path(dest)
    if target.is_file() and target.stat().st_size >= MIN_VALID_BYTES and not force:
        print(f"模型已存在，跳过下载：{target}")
        return target

    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".part")
    print(f"正在下载模型：{url}")
    request = urllib.request.Request(url, headers={"User-Agent": "posture-coach-fetch-model/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response, open(tmp, "wb") as fh:
            while True:
                chunk = response.read(64 * 1024)
                if not chunk:
                    break
                fh.write(chunk)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(
            f"模型下载失败：{exc}。请检查网络；如需代理请先设置 HTTPS_PROXY 环境变量后重试。"
        ) from exc

    size = tmp.stat().st_size
    if size < MIN_VALID_BYTES:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"下载的文件不完整（仅 {size} 字节），已删除，请重新运行脚本")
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
