"""冒烟测试：db.py 建表与写入函数（任务 C2）。

用法（项目根目录）：python tests/smoke_db.py
使用临时数据库文件，不碰 data/posture.db。
"""

from __future__ import annotations

import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import (
    create_session,
    end_session,
    get_connection,
    init_db,
    insert_alert,
    insert_posture_log,
)


def main() -> int:
    """在临时数据库上验证三张表的建表与写入函数，全部通过返回 0。"""
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "sub" / "posture_test.db"  # 父目录不存在，验证自动创建
        init_db(db_path)
        init_db(db_path)  # 幂等

        # 1. 三张表都已创建
        conn = get_connection(db_path)
        try:
            names = {row["name"] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            indexes = {row["name"] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        finally:
            conn.close()
        assert {"sessions", "posture_logs", "alerts"} <= names, names
        assert {"idx_posture_logs_ts", "idx_alerts_ts"} <= indexes, indexes

        # 2. 会话：创建 → 重复创建报错 → 结束 → 重复结束返回 False
        create_session("s_test_001", "2026-12-21T20:00:00", db_path)
        try:
            create_session("s_test_001", "2026-12-21T20:00:01", db_path)
            raise AssertionError("重复 session_id 应当报错")
        except ValueError:
            pass
        assert end_session("s_test_001", "2026-12-21T20:30:00", db_path) is True
        assert end_session("s_test_001", "2026-12-21T20:31:00", db_path) is False

        # 3. 检测记录：正常写入 + 缺省指标为 NULL + 参数校验
        log_id = insert_posture_log(
            "s_test_001", "2026-12-21T20:10:00", "bad", 60, True,
            {"head_forward": 0.02, "torso_lean": None, "shoulder_tilt": 0.05}, db_path,
        )
        log_id2 = insert_posture_log("s_test_001", "2026-12-21T20:10:01", "good", 100, db_path=db_path)
        assert log_id == 1 and log_id2 == 2
        for bad_args in ({"status": "unknown"}, {"metrics": {"foo": 1.0}}):
            kwargs = {"session_id": "s_test_001", "ts": "2026-12-21T20:10:02", "status": "good", "score": 100, "db_path": db_path}
            kwargs.update(bad_args)
            try:
                insert_posture_log(**kwargs)
                raise AssertionError(f"应当报错：{bad_args}")
            except ValueError:
                pass

        # 4. 提醒：体态 + 久坐
        assert insert_alert("2026-12-21T20:10:02", "posture", "高低肩：请调整坐姿", "s_test_001", "shoulder_tilt", db_path) == 1
        assert insert_alert("2026-12-21T20:45:00", "sit", "已连续坐 45 分钟，起来动一动吧", "s_test_001", None, db_path) == 2
        try:
            insert_alert("2026-12-21T20:45:00", "other", "x", db_path=db_path)
            raise AssertionError("非法 kind 应当报错")
        except ValueError:
            pass

        # 5. 回读核对
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        try:
            session = conn.execute("SELECT * FROM sessions WHERE session_id = 's_test_001'").fetchone()
            assert session["started_at"] == "2026-12-21T20:00:00"
            assert session["ended_at"] == "2026-12-21T20:30:00"
            logs = conn.execute("SELECT * FROM posture_logs ORDER BY id").fetchall()
            assert len(logs) == 2
            assert logs[0]["status"] == "bad" and logs[0]["score"] == 60
            assert logs[0]["head_forward"] == 0.02 and logs[0]["torso_lean"] is None
            assert logs[1]["present"] == 1 and logs[1]["head_forward"] is None
            alerts = conn.execute("SELECT * FROM alerts ORDER BY id").fetchall()
            assert len(alerts) == 2
            assert alerts[0]["kind"] == "posture" and alerts[0]["metric"] == "shoulder_tilt"
            assert alerts[1]["kind"] == "sit" and alerts[1]["metric"] is None
        finally:
            conn.close()

    print("db 冒烟测试全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
