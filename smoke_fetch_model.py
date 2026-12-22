"""C1 补充测试：fetch_model.py 的下载完整性校验（不联网，使用假的 HTTP 响应）。

用法（项目根目录）：python tests/smoke_fetch_model.py
背景：网络中断时 response.read() 可能只提前返回空而不抛异常，必须核对收到的字节数，
否则会把残缺的 .task 当成模型保存下来（MediaPipe 加载时报 FileNotFoundError）。
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import Self
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts import fetch_model as fm


class _FakeResponse:
    """只实现 urlopen 返回值被用到的最小接口：headers / read / 上下文管理器。"""

    def __init__(self, body_size: int, declared: int | None) -> None:
        """构造假响应：实际只给 body_size 字节，Content-Length 声明 declared 字节。"""
        self._left = body_size
        self.headers = {} if declared is None else {"Content-Length": str(declared)}

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False

    def read(self, amount: int = -1) -> bytes:
        """按 urllib 的习惯分块返回数据，读完后返回空字节。"""
        if self._left <= 0:
            return b""
        n = self._left if amount < 0 else min(amount, self._left)
        self._left -= n
        return b"\0" * n


def test_truncated_download_is_rejected() -> None:
    """每次只收到 1000 / 5000 字节：重试 3 次后抛 RuntimeError，不留目标文件也不留 .part。"""
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / "pose.task"
        with (
            mock.patch.object(
                fm.urllib.request, "urlopen",
                side_effect=lambda *a, **k: _FakeResponse(1000, 5000),
            ) as mocked,
            mock.patch.object(fm.time, "sleep"),
        ):
            try:
                fm.download_model(dest=dest, force=True, url="https://example.test/model.task")
                raise AssertionError("残缺下载应抛出 RuntimeError")
            except RuntimeError as exc:
                assert "不完整" in str(exc) and "1000" in str(exc), exc
        assert mocked.call_count == fm.DOWNLOAD_ATTEMPTS
        assert not dest.exists()
        assert not dest.with_name(dest.name + ".part").exists()


def test_truncated_attempt_is_retried_then_succeeds() -> None:
    """第一次断开、第二次完整：自动重试后应成功保存。"""
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / "pose.task"
        size = fm.MIN_VALID_BYTES
        responses = [_FakeResponse(1000, size), _FakeResponse(size, size)]
        with (
            mock.patch.object(fm.urllib.request, "urlopen", side_effect=responses) as mocked,
            mock.patch.object(fm.time, "sleep"),
        ):
            result = fm.download_model(dest=dest, url="https://example.test/model.task")
        assert result == dest and dest.stat().st_size == size
        assert mocked.call_count == 2


def test_complete_download_is_saved() -> None:
    """完整下载：保存为 1 MB 的测试文件；再次调用时已存在且校验通过，不再联网。"""
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / "sub" / "pose.task"
        size = fm.MIN_VALID_BYTES
        with mock.patch.object(
            fm.urllib.request, "urlopen", return_value=_FakeResponse(size, size)
        ) as mocked:
            result = fm.download_model(dest=dest, url="https://example.test/model.task")
        assert result == dest and dest.stat().st_size == size
        mocked.assert_called_once()
        with mock.patch.object(
            fm.urllib.request, "urlopen", side_effect=AssertionError("校验通过后不应再次联网")
        ):
            assert fm.download_model(dest=dest, url="https://example.test/model.task") == dest


def test_incomplete_existing_file_is_redownloaded() -> None:
    """已存在但残缺的文件（如 3.6 MB 的半截模型）不能被当成“已存在”跳过。"""
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / "pose.task"
        dest.write_bytes(b"\0" * 100)
        size = fm.MIN_VALID_BYTES
        with mock.patch.object(
            fm.urllib.request, "urlopen", return_value=_FakeResponse(size, size)
        ) as mocked:
            result = fm.download_model(dest=dest, url="https://example.test/model.task")
        assert result == dest and dest.stat().st_size == size
        mocked.assert_called_once()


def test_official_model_size_check() -> None:
    """官方模型地址下，大小不是 5,777,746 字节就判定为不完整。"""
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / "pose.task"
        dest.write_bytes(b"\0" * 3_637_248)  # 实测网络中断时留下的半截大小
        problem = fm._model_problem(dest, fm.MODEL_URL)
        assert problem is not None and "应为 5777746" in problem, problem
        assert fm._model_problem(Path(tmp) / "absent.task", fm.MODEL_URL) == "文件不存在"


def main() -> int:
    """依次运行 fetch_model 的离线测试，全部通过返回 0。"""
    test_truncated_download_is_rejected()
    print("✓ 残缺下载重试 3 次后报错并清理 .part")
    test_truncated_attempt_is_retried_then_succeeds()
    print("✓ 中途断开后自动重试可成功保存")
    test_complete_download_is_saved()
    print("✓ 完整下载可保存，已存在且完整时跳过")
    test_incomplete_existing_file_is_redownloaded()
    print("✓ 残缺旧文件会触发重新下载")
    test_official_model_size_check()
    print("✓ 官方模型大小校验")
    print("C1 模型下载完整性测试全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
