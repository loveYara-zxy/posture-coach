"""C3 冒烟测试：今日统计口径与 GET /api/stats/today。

用法（项目根目录）：python tests/smoke_stats.py
使用临时数据库，不碰 data/posture.db；口径对照 docs/api.md v1.0 第 2.5 节。
"""

from __future__ import annotations

import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import config, create_app, db


def _iso(dt: datetime) -> str:
    """格式化为接口约定的本地时间戳 YYYY-MM-DDTHH:MM:SS。"""
    return dt.strftime("%Y-%m-%dT%H:%M:%S")


def test_empty_db() -> None:
    """空库：三个数字都是 0；date 回显传入值，不传则为服务器本地今天。"""
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "posture.db"
        stats = db.get_today_stats(date="2026-12-21", db_path=db_path)
        assert stats == {
            "date": "2026-12-21",
            "detect_seconds": 0,
            "good_ratio": 0.0,
            "alert_count": 0,
        }, stats
        today = db.get_today_stats(db_path=db_path)
        assert today["date"] == datetime.now().strftime("%Y-%m-%d")
        assert isinstance(today["detect_seconds"], int) and isinstance(today["alert_count"], int)
        assert isinstance(today["good_ratio"], float)


def test_detect_seconds_by_started_date() -> None:
    """检测时长：按 started_at 的本地日期归日；跨天会话整段算给开始那天。"""
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "posture.db"
        # 12-20 23:50 开始、12-21 00:10 结束的跨天会话：1200 秒全部归 12-20
        db.create_session("s_cross", "2026-12-20T23:50:00", db_path)
        db.end_session("s_cross", "2026-12-21T00:10:00", db_path)
        # 12-21 当天的会话：630 秒
        db.create_session("s_day", "2026-12-21T09:00:00", db_path)
        db.end_session("s_day", "2026-12-21T09:10:30", db_path)
        # 结束时间早于开始时间的脏数据：按 0 计，不影响其他会话
        db.create_session("s_bad", "2026-12-21T11:00:00", db_path)
        db.end_session("s_bad", "2026-12-21T10:00:00", db_path)

        assert db.get_today_stats(date="2026-12-20", db_path=db_path)["detect_seconds"] == 1200
        assert db.get_today_stats(date="2026-12-21", db_path=db_path)["detect_seconds"] == 630
        assert db.get_today_stats(date="2026-12-19", db_path=db_path)["detect_seconds"] == 0


def test_ongoing_session_counts_to_now() -> None:
    """进行中的会话（ended_at 为空）算到当前时刻，结束后固定为实际时长。"""
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "posture.db"
        now = datetime.now().replace(microsecond=0)
        db.create_session("s_live", _iso(now - timedelta(seconds=125)), db_path)
        stats = db.get_today_stats(db_path=db_path)
        assert 125 <= stats["detect_seconds"] <= 130, stats
        db.end_session("s_live", _iso(now - timedelta(seconds=5)), db_path)
        assert db.get_today_stats(db_path=db_path)["detect_seconds"] == 120


def test_good_ratio_and_alert_count() -> None:
    """良好率 = 当日 good 记录数 / 当日记录总数（3 位小数）；提醒数 = 当日 alerts 全部记录数。"""
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "posture.db"
        for sid, started, ended in (
            ("s_a", "2026-12-21T09:00:00", "2026-12-21T09:10:00"),
            ("s_b", "2026-12-20T09:00:00", "2026-12-20T09:10:00"),
        ):
            db.create_session(sid, started, db_path)
            db.end_session(sid, ended, db_path)
        # 12-21：good 2 条 / 共 3 条 → 0.667
        db.insert_posture_log("s_a", "2026-12-21T09:00:01", "good", 100, db_path=db_path)
        db.insert_posture_log("s_a", "2026-12-21T09:00:02", "good", 100, db_path=db_path)
        db.insert_posture_log("s_a", "2026-12-21T09:00:03", "bad", 60, db_path=db_path)
        # 12-20：good 1 条 / 共 2 条 → 0.5，不能混进 12-21
        db.insert_posture_log("s_b", "2026-12-20T09:00:01", "good", 100, db_path=db_path)
        db.insert_posture_log("s_b", "2026-12-20T09:00:02", "bad", 60, db_path=db_path)
        # 12-21：体态提醒 + 久坐提醒各一条 → 2；12-20 的不算
        db.insert_alert(
            "2026-12-21T09:00:04", "posture", "头前伸/低头：请调整坐姿",
            session_id="s_a", metric="head_forward", db_path=db_path,
        )
        db.insert_alert(
            "2026-12-21T09:45:00", "sit", "已连续坐 45 分钟，起来动一动吧",
            session_id="s_a", db_path=db_path,
        )
        db.insert_alert(
            "2026-12-20T09:00:04", "posture", "高低肩：请调整坐姿",
            session_id="s_b", metric="shoulder_tilt", db_path=db_path,
        )

        stats = db.get_today_stats(date="2026-12-21", db_path=db_path)
        assert stats == {
            "date": "2026-12-21",
            "detect_seconds": 600,
            "good_ratio": 0.667,
            "alert_count": 2,
        }, stats
        other = db.get_today_stats(date="2026-12-20", db_path=db_path)
        assert other["good_ratio"] == 0.5 and other["alert_count"] == 1, other
        # 无记录的日子良好率为 0.0，提醒数为 0
        none = db.get_today_stats(date="2026-12-19", db_path=db_path)
        assert none["good_ratio"] == 0.0 and none["alert_count"] == 0, none


def test_api_stats_today() -> None:
    """GET /api/stats/today 返回 ok + 四个字段，数字与数据层口径一致。"""
    with tempfile.TemporaryDirectory() as tmp:
        original_db_path = config.DB_PATH
        try:
            config.DB_PATH = Path(tmp) / "posture.db"
            now = datetime.now().replace(microsecond=0)
            # 今天的一段已结束会话：120 秒
            db.create_session("s_api", _iso(now - timedelta(minutes=10)))
            db.end_session("s_api", _iso(now - timedelta(minutes=8)))
            # 3 good + 1 bad → good_ratio = 0.75
            for i in range(3):
                db.insert_posture_log("s_api", _iso(now - timedelta(seconds=10 - i)), "good", 100)
            db.insert_posture_log("s_api", _iso(now - timedelta(seconds=5)), "bad", 60)
            db.insert_alert(
                _iso(now - timedelta(seconds=4)), "posture", "头前伸/低头：请调整坐姿",
                session_id="s_api", metric="head_forward",
            )
            db.insert_alert(
                _iso(now - timedelta(seconds=3)), "sit", "已连续坐 45 分钟，起来动一动吧", session_id="s_api",
            )

            client = create_app().test_client()
            resp = client.get("/api/stats/today")
            body = resp.get_json()
            assert resp.status_code == 200 and body["ok"] is True
            assert set(body) == {"ok", "date", "detect_seconds", "good_ratio", "alert_count"}
            assert body["date"] == now.strftime("%Y-%m-%d")
            assert body["detect_seconds"] == 120, body
            assert body["good_ratio"] == 0.75, body
            assert body["alert_count"] == 2, body
        finally:
            config.DB_PATH = original_db_path


def main() -> int:
    """依次运行今日统计的各项冒烟测试，全部通过返回 0。"""
    test_empty_db()
    print("✓ 空库：0 秒 / 0.0 / 0 条")
    test_detect_seconds_by_started_date()
    print("✓ 检测时长按 started_at 归日，跨天会话不重复计")
    test_ongoing_session_counts_to_now()
    print("✓ 进行中会话算到当前，结束后固定")
    test_good_ratio_and_alert_count()
    print("✓ 良好率按当日记录、提醒数含两类提醒")
    test_api_stats_today()
    print("✓ GET /api/stats/today 返回结构与数字")
    print("C3 今日统计冒烟测试全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
