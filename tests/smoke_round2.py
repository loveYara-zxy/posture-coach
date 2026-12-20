"""第 2 轮后端冒烟测试：三项指标、校准、评分、提醒计时与全部接口（A5–A10）。

用法（项目根目录）：python tests/smoke_round2.py
不依赖摄像头：接口测试用假引擎返回构造好的关键点、用假时钟推进提醒计时、数据库用临时文件。
"""

from __future__ import annotations

import base64
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2
import numpy as np

from app import baseline as baseline_mod
from app import config, create_app, db, routes
from app import tracker as tracker_mod
from app.baseline import Calibrator
from app.metrics import RawMetrics, evaluate_metrics, extract_raw_metrics
from app.pose_engine import PoseResult
from app.scoring import compute_score, compute_status
from app.tracker import PostureTracker

METRIC_NAMES = ("head_forward", "torso_lean", "shoulder_tilt")


def make_landmarks(
    h: float = 0.05,
    v: float = 0.25,
    t: float = 0.03,
    s: float = 0.01,
    visibility: float = 1.0,
) -> list[dict[str, float]]:
    """构造 33 个关键点：肩宽≈0.2、躯干长≈0.3，h/v/t/s 分别近似对应四项原始量。"""
    lm: list[dict[str, float]] = [{"x": 0.5, "y": 0.5, "z": 0.0, "visibility": visibility} for _ in range(33)]
    lean_x = t * 0.3
    sx_mid = 0.5 + lean_x
    lm[11].update(x=0.6 + lean_x, y=0.4 - s * 0.1, visibility=visibility)
    lm[12].update(x=0.4 + lean_x, y=0.4 + s * 0.1, visibility=visibility)
    ear_mid_x = sx_mid + h * 0.2
    lm[7].update(x=ear_mid_x - 0.02, y=0.3, visibility=visibility)
    lm[8].update(x=ear_mid_x + 0.02, y=0.3, visibility=visibility)
    lm[0].update(x=sx_mid, y=0.4 - v * 0.2, visibility=visibility)
    lm[23].update(x=0.6, y=0.7, visibility=visibility)
    lm[24].update(x=0.4, y=0.7, visibility=visibility)
    return lm


def _bad_map(bad: dict[str, bool]) -> dict[str, dict[str, bool]]:
    return {name: {"bad": bad.get(name, False), "available": True} for name in METRIC_NAMES}


def test_metrics_and_scoring() -> None:
    # 1. 原始量提取
    raw = extract_raw_metrics(make_landmarks())
    assert raw.is_complete()
    assert abs(raw.head_forward - 0.05) < 1e-3
    assert abs(raw.head_drop - 0.25) < 1e-3
    assert abs(raw.torso_lean - 0.03) < 1e-3
    assert abs(raw.shoulder_tilt - 0.01) < 1e-3
    raw_low = extract_raw_metrics(make_landmarks(visibility=0.2))
    assert raw_low == RawMetrics() and not raw_low.is_complete()

    # 2. 未校准：value 为原始值，bad 全 False，score=100
    metrics = evaluate_metrics(raw, None)
    assert list(metrics) == list(METRIC_NAMES)
    assert all(metrics[k]["available"] and metrics[k]["bad"] is False for k in METRIC_NAMES)
    assert metrics["head_forward"]["value"] == round(raw.head_forward, 4)
    assert metrics["head_forward"]["threshold"] == 0.06
    assert compute_score(metrics) == 100 and compute_status(metrics) == "good"

    # 3. 校准后：头前伸偏移 0.08 超阈（0.06），其余正常 → 扣 40 分
    base = extract_raw_metrics(make_landmarks())
    cur = extract_raw_metrics(make_landmarks(h=0.13, v=0.25, t=0.03, s=0.01))
    m = evaluate_metrics(cur, base)
    assert abs(m["head_forward"]["value"] - 0.08) < 1e-3 and m["head_forward"]["bad"] is True
    assert m["torso_lean"]["bad"] is False and m["shoulder_tilt"]["bad"] is False
    assert compute_score(m) == 60 and compute_status(m) == "bad"

    # 4. 灵敏度：同一偏移 0.08，high→阈值 0.042 不良，low→阈值 0.09 不判不良
    high = evaluate_metrics(cur, base, "high")
    low = evaluate_metrics(cur, base, "low")
    assert high["head_forward"]["threshold"] == 0.042 and high["head_forward"]["bad"] is True
    assert low["head_forward"]["threshold"] == 0.09 and low["head_forward"]["bad"] is False
    assert evaluate_metrics(cur, base, "invalid")["head_forward"]["threshold"] == 0.06

    # 5. 低头计入、抬头不计入
    b = {"head_forward": base.head_forward or 0.0, "head_drop": base.head_drop or 0.0,
         "torso_lean": base.torso_lean, "shoulder_tilt": base.shoulder_tilt}
    drop = evaluate_metrics(RawMetrics(head_forward=b["head_forward"], head_drop=b["head_drop"] - 0.1,
                                       torso_lean=b["torso_lean"], shoulder_tilt=b["shoulder_tilt"]), base)
    up = evaluate_metrics(RawMetrics(head_forward=b["head_forward"], head_drop=b["head_drop"] + 0.1,
                                     torso_lean=b["torso_lean"], shoulder_tilt=b["shoulder_tilt"]), base)
    assert abs(drop["head_forward"]["value"] - 0.1) < 1e-3 and drop["head_forward"]["bad"] is True
    assert up["head_forward"]["value"] == 0.0 and up["head_forward"]["bad"] is False

    # 6. 不可用指标与评分边界
    partial = RawMetrics(head_forward=0.05, head_drop=0.25, torso_lean=0.03, shoulder_tilt=None)
    mp = evaluate_metrics(partial, base)
    assert mp["shoulder_tilt"] == {"value": None, "threshold": 0.04, "bad": False, "available": False}
    assert compute_score(_bad_map({"head_forward": True, "torso_lean": True})) == 25
    assert compute_score(_bad_map({"head_forward": True, "torso_lean": True, "shoulder_tilt": True})) == 0


def test_calibrator() -> None:
    cal = Calibrator(required=5)
    assert cal.status().collected == 0 and cal.baseline is None
    ignored = cal.submit(RawMetrics(head_forward=0.05))
    assert ignored.ignored and ignored.collected == 0 and ignored.warning and cal.baseline is None

    raws = [
        RawMetrics(head_forward=0.04 + i * 0.01, head_drop=0.25, torso_lean=0.03, shoulder_tilt=0.01)
        for i in range(5)
    ]  # head_forward: 0.04,0.05,0.06,0.07,0.08 → 中位数 0.06
    for i, rw in enumerate(raws):
        st = cal.submit(rw)
        if i < 4:
            assert not st.done and st.collected == i + 1 and st.baseline is None
        else:
            assert st.done and st.collected == 5
            assert st.baseline == {"head_forward": 0.06, "head_drop": 0.25, "torso_lean": 0.03, "shoulder_tilt": 0.01}
    assert cal.baseline is not None and cal.baseline.head_forward == 0.06

    # 完成后下一次调用自动开始新一轮采集，旧基线保留到新基线产生
    st = cal.submit(raws[0])
    assert not st.done and st.collected == 1 and cal.baseline is not None
    cal.reset()
    assert cal.status().collected == 0 and cal.baseline is not None


def test_tracker() -> None:
    tr = PostureTracker(hold_seconds=3.0, cooldown_seconds=10.0, sit_reminder_minutes=45)
    tr.start_session(0.0)
    inactive = {"active": False, "triggered": False, "metric": None, "message": None}
    assert tr.update(_bad_map({}), 0.0).alert == inactive

    head_bad = _bad_map({"head_forward": True})
    assert tr.update(head_bad, 1.0).alert == inactive
    assert tr.update(head_bad, 3.9).alert == inactive  # 2.9 秒
    out = tr.update(head_bad, 4.0)  # 满 3 秒
    assert out.alert == {"active": True, "triggered": True, "metric": "head_forward",
                         "message": "头前伸/低头：请调整坐姿"}
    out = tr.update(head_bad, 4.5)  # 持续期间不再触发
    assert out.alert["active"] is True and out.alert["triggered"] is False and out.alert["metric"] == "head_forward"
    assert tr.update(_bad_map({}), 5.0).alert == inactive  # 改善复位

    # 冷却：再次连续不良满 3 秒但在 10 秒冷却内不触发，冷却结束后的那一帧触发
    assert tr.update(head_bad, 6.0).alert["active"] is False
    assert tr.update(head_bad, 9.0).alert["active"] is False
    out = tr.update(head_bad, 14.0)  # 距上次触发 4.0 已满 10 秒
    assert out.alert["active"] is True and out.alert["triggered"] is True

    # 多指标同时超时：只提醒权重最高者；其恢复后另一项若仍不良则接续提醒
    tr2 = PostureTracker()
    tr2.start_session(0.0)
    both = _bad_map({"torso_lean": True, "shoulder_tilt": True})
    tr2.update(both, 0.0)
    out = tr2.update(both, 3.0)
    assert out.alert["metric"] == "torso_lean" and out.alert["triggered"] is True
    out = tr2.update(_bad_map({"shoulder_tilt": True}), 3.5)
    assert out.alert["metric"] == "shoulder_tilt" and out.alert["triggered"] is True

    # 久坐提醒：满 45 分钟只触发一次
    tr3 = PostureTracker()
    tr3.start_session(100.0)
    out = tr3.update(_bad_map({}), 100.0 + 44 * 60)
    assert out.sit_minutes == 44 and out.sit_reminder == {"triggered": False, "message": None}
    out = tr3.update(_bad_map({}), 100.0 + 45 * 60)
    assert out.sit_minutes == 45 and out.sit_reminder["triggered"] is True and out.sit_reminder["message"]
    out = tr3.update(_bad_map({}), 100.0 + 45 * 60 + 1)
    assert out.sit_minutes == 45 and out.sit_reminder == {"triggered": False, "message": None}
    tr3.end_session()
    out = tr3.update(_bad_map({}), 100.0 + 46 * 60)
    assert out.sit_minutes == 0 and out.sit_reminder["triggered"] is False


class _FakeEngine:
    """假推理引擎：忽略图片内容，返回当前设置的构造关键点。"""

    def __init__(self) -> None:
        self.landmarks = make_landmarks()

    def detect(self, _bgr: np.ndarray) -> PoseResult:
        return PoseResult(present=True, landmarks=[dict(p) for p in self.landmarks], width=640, height=480)


def test_routes() -> None:
    ok, buf = cv2.imencode(".jpg", np.zeros((240, 320, 3), dtype=np.uint8))
    assert ok
    image = "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode("ascii")

    with tempfile.TemporaryDirectory() as tmp:
        orig_db_path = config.DB_PATH
        orig_get_engine = routes.get_engine
        orig_monotonic = time.monotonic
        clock = [1000.0]
        try:
            config.DB_PATH = Path(tmp) / "posture.db"
            fake = _FakeEngine()
            routes.get_engine = lambda: fake  # type: ignore[assignment]
            time.monotonic = lambda: clock[0]  # type: ignore[assignment]
            baseline_mod.reset_calibrator()
            tracker_mod.reset_tracker()
            routes._active_session = None
            client = create_app().test_client()

            # 健康检查
            r = client.get("/api/health")
            assert r.status_code == 200 and r.get_json() == {"ok": True, "model_ready": True}

            # 未校准 detect
            r = client.post("/api/detect", json={"image": image})
            body = r.get_json()
            assert r.status_code == 200 and body["ok"] and body["present"]
            assert body["calibrated"] is False and body["score"] == 100 and body["status"] == "good"
            assert body["metric_names"] == list(METRIC_NAMES) and len(body["landmarks"]) == 33
            assert all(body["metrics"][k]["bad"] is False and body["metrics"][k]["available"] for k in METRIC_NAMES)
            assert body["alert"] == {"active": False, "triggered": False, "metric": None, "message": None}
            assert body["sit_minutes"] == 0 and body["sit_reminder"] == {"triggered": False, "message": None}

            # 错误分支
            assert client.post("/api/detect", json={}).status_code == 400
            assert client.post("/api/detect", data="not json", content_type="application/json").status_code == 400
            assert client.post("/api/detect", json={"image": "bad!!"}).status_code == 400
            assert client.post("/api/calibrate", json={}).status_code == 400
            assert client.post("/api/session/end", json={}).get_json() == {
                "ok": True, "session_id": None, "duration_seconds": 0,
            }

            # 校准：不完整帧被忽略
            fake.landmarks = make_landmarks(visibility=0.1)
            b = client.post("/api/calibrate", json={"image": image}).get_json()
            assert b["ok"] and b["ignored"] is True and b["collected"] == 0 and b["warning"]

            # 校准：30 帧完整帧 → 产出基线
            base_lm = make_landmarks(h=0.05, v=0.25, t=0.03, s=0.01)
            fake.landmarks = base_lm
            for i in range(30):
                b = client.post("/api/calibrate", json={"image": image}).get_json()
                assert b["ok"] and b["collected"] == i + 1 and b["required"] == 30
            assert b["done"] is True and b["ignored"] is False
            assert set(b["baseline"]) == {"head_forward", "head_drop", "torso_lean", "shoulder_tilt"}
            assert abs(b["baseline"]["head_forward"] - 0.05) < 1e-3
            assert abs(b["baseline"]["head_drop"] - 0.25) < 1e-3
            assert abs(b["baseline"]["torso_lean"] - 0.03) < 1e-3
            assert abs(b["baseline"]["shoulder_tilt"] - 0.01) < 1e-3

            # reset 不带图片：仅清空进度
            b = client.post("/api/calibrate", json={"reset": True}).get_json()
            assert b["ok"] and b["done"] is False and b["collected"] == 0 and b["baseline"] is None

            # 开始会话
            r = client.post("/api/session/start", json={})
            s = r.get_json()
            assert r.status_code == 200 and s["ok"] and s["session_id"].startswith("s_")
            sid = s["session_id"]

            # 校准后端正姿势：满分
            clock[0] = 1000.1
            b = client.post("/api/detect", json={"image": image, "session_id": sid}).get_json()
            assert b["calibrated"] is True and b["score"] == 100 and b["status"] == "good"
            assert b["metrics"]["head_forward"]["value"] == 0.0

            # 头前伸 0.08：立即判不良但未满 3 秒不提醒
            fake.landmarks = make_landmarks(h=0.13, v=0.25, t=0.03, s=0.01)
            clock[0] = 1001.0
            b = client.post("/api/detect", json={"image": image, "session_id": sid}).get_json()
            assert b["status"] == "bad" and b["score"] == 60 and b["metrics"]["head_forward"]["bad"] is True
            assert b["alert"]["active"] is False and b["alert"]["triggered"] is False
            clock[0] = 1003.9
            b = client.post("/api/detect", json={"image": image, "session_id": sid}).get_json()
            assert b["alert"]["active"] is False
            clock[0] = 1004.0
            b = client.post("/api/detect", json={"image": image, "session_id": sid}).get_json()
            assert b["alert"] == {"active": True, "triggered": True, "metric": "head_forward",
                                  "message": "头前伸/低头：请调整坐姿"}
            clock[0] = 1004.5
            b = client.post("/api/detect", json={"image": image, "session_id": sid}).get_json()
            assert b["alert"]["active"] is True and b["alert"]["triggered"] is False

            # 恢复良好 → 复位
            fake.landmarks = base_lm
            clock[0] = 1005.0
            b = client.post("/api/detect", json={"image": image, "session_id": sid}).get_json()
            assert b["alert"]["active"] is False and b["status"] == "good"

            # 久坐满 45 分钟只触发一次
            clock[0] = 1000.0 + 45 * 60
            b = client.post("/api/detect", json={"image": image, "session_id": sid}).get_json()
            assert b["sit_minutes"] == 45 and b["sit_reminder"]["triggered"] is True and b["sit_reminder"]["message"]
            clock[0] = 1000.0 + 45 * 60 + 1.0
            b = client.post("/api/detect", json={"image": image, "session_id": sid}).get_json()
            assert b["sit_minutes"] == 45 and b["sit_reminder"] == {"triggered": False, "message": None}

            # 数据库写入：检测记录 8 条（good 4 条），提醒 2 条（体态 + 久坐）
            conn = db.get_connection()
            try:
                log_count = conn.execute("SELECT COUNT(*) FROM posture_logs WHERE session_id = ?", (sid,)).fetchone()[0]
                good_count = conn.execute(
                    "SELECT COUNT(*) FROM posture_logs WHERE session_id = ? AND status = 'good'", (sid,)
                ).fetchone()[0]
                alert_rows = conn.execute("SELECT kind, metric FROM alerts WHERE session_id = ? ORDER BY id", (sid,)).fetchall()
            finally:
                conn.close()
            assert log_count == 8 and good_count == 4, (log_count, good_count)
            assert [tuple(row) for row in alert_rows] == [("posture", "head_forward"), ("sit", None)]

            # 今日统计
            st = client.get("/api/stats/today").get_json()
            assert st["ok"] is True and set(st) == {"ok", "date", "detect_seconds", "good_ratio", "alert_count"}
            assert st["date"] == datetime.now().strftime("%Y-%m-%d")
            assert st["alert_count"] == 2 and st["good_ratio"] == 0.5
            assert isinstance(st["detect_seconds"], int) and st["detect_seconds"] >= 0

            # 结束会话
            assert client.post("/api/session/end", json={"session_id": "wrong"}).status_code == 400
            e = client.post("/api/session/end", json={"session_id": sid}).get_json()
            assert e["ok"] and e["session_id"] == sid and isinstance(e["duration_seconds"], int)
            assert client.post("/api/session/end", json={}).get_json() == {
                "ok": True, "session_id": None, "duration_seconds": 0,
            }
        finally:
            config.DB_PATH = orig_db_path
            routes.get_engine = orig_get_engine
            time.monotonic = orig_monotonic
            baseline_mod.reset_calibrator()
            tracker_mod.reset_tracker()
            routes._active_session = None


def main() -> int:
    """依次运行各模块测试，全部通过返回 0。"""
    test_metrics_and_scoring()
    print("✓ 指标与评分")
    test_calibrator()
    print("✓ 一键校准")
    test_tracker()
    print("✓ 提醒与久坐计时")
    test_routes()
    print("✓ 全部接口端到端")
    print("第 2 轮后端冒烟测试全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
