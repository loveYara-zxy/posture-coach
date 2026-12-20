"""Flask 路由（REST 接口，任务 A10），接口约定见 docs/api.md v1.0。

- POST /api/detect          关键点 + 三项指标 + 评分 + 提醒 + 久坐（活动会话下写入数据库）
- POST /api/calibrate       一键校准逐帧提交，满 30 帧返回基线
- POST /api/session/start   开始检测会话
- POST /api/session/end     结束当前会话
- GET  /api/stats/today     今日统计（数据层口径见 db.get_today_stats）
- GET  /api/health          健康检查
"""

from __future__ import annotations

import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime

from flask import Blueprint, current_app, jsonify, request

from . import config, db
from .baseline import CalibrationStatus, get_calibrator
from .metrics import METRIC_NAMES, RawMetrics, evaluate_metrics, extract_raw_metrics
from .pose_engine import decode_base64_image, get_engine
from .scoring import compute_score, compute_status
from .tracker import TrackerOutput, get_tracker

api_bp = Blueprint("api", __name__, url_prefix="/api")


@dataclass
class _ActiveSession:
    """进程内当前的检测会话状态。"""

    session_id: str
    started_wall: datetime
    started_mono: float


_state_lock = threading.Lock()
_active_session: _ActiveSession | None = None


def _now_wall() -> datetime:
    """当前本地时间（精确到秒）。"""
    return datetime.now().replace(microsecond=0)


def _iso(dt: datetime) -> str:
    """格式化为接口约定的时间戳字符串 YYYY-MM-DDTHH:MM:SS。"""
    return dt.strftime("%Y-%m-%dT%H:%M:%S")


def _error(message: str, status: int):
    """统一的错误响应：{"ok": false, "error": ...} + HTTP 状态码。"""
    return jsonify({"ok": False, "error": message}), status


def _json_body() -> dict | None:
    """读取 JSON 对象请求体；不是 JSON 对象时返回 None。"""
    payload = request.get_json(silent=True)
    return payload if isinstance(payload, dict) else None


def _calibration_response(status: CalibrationStatus):
    """把 CalibrationStatus 转成 /api/calibrate 的统一响应。"""
    return jsonify(
        {
            "ok": True,
            "done": status.done,
            "collected": status.collected,
            "required": status.required,
            "ignored": status.ignored,
            "warning": status.warning,
            "baseline": status.baseline,
        }
    )


def _persist_detection(
    session_id: str,
    ts: str,
    status: str,
    score: int,
    present: bool,
    metrics: dict[str, dict[str, object]],
    output: TrackerOutput,
) -> None:
    """把一帧检测结果写入数据库；写库失败只记录日志，不影响检测返回。"""
    try:
        values = {name: metrics[name]["value"] for name in METRIC_NAMES}
        db.insert_posture_log(session_id, ts, status, score, present, values)
        alert = output.alert
        if alert.get("triggered") is True:
            db.insert_alert(
                ts,
                "posture",
                str(alert["message"]),
                session_id=session_id,
                metric=str(alert["metric"]),
            )
        sit = output.sit_reminder
        if sit.get("triggered") is True:
            db.insert_alert(ts, "sit", str(sit["message"]), session_id=session_id, metric=None)
    except sqlite3.Error as exc:
        current_app.logger.warning("写入数据库失败：%s", exc)


@api_bp.get("/health")
def health():
    """健康检查：前端据此判断后端是否在线（成员 B 的“后端断开”异常提示用）。"""
    try:
        get_engine()
        model_ready = True
    except FileNotFoundError:
        model_ready = False
    return jsonify({"ok": True, "model_ready": model_ready})


@api_bp.post("/detect")
def detect():
    """接收一帧 base64 图片，返回关键点、三项指标、评分、提醒与久坐状态。"""
    payload = _json_body()
    if payload is None:
        return _error("请求体必须是 JSON 对象", 400)
    image_data = payload.get("image")
    if not isinstance(image_data, str) or not image_data.strip():
        return _error("缺少 image 字段", 400)
    try:
        bgr = decode_base64_image(image_data)
    except ValueError as exc:
        return _error(str(exc), 400)
    try:
        engine = get_engine()
    except FileNotFoundError as exc:
        return _error(str(exc), 503)

    result = engine.detect(bgr)

    sensitivity = payload.get("sensitivity")
    if not isinstance(sensitivity, str) or sensitivity not in config.SENSITIVITY_FACTORS:
        sensitivity = config.DEFAULT_SENSITIVITY

    calibrator = get_calibrator()
    baseline = calibrator.baseline
    calibrated = baseline is not None
    raw = extract_raw_metrics(result.landmarks) if result.present else RawMetrics()
    metrics = evaluate_metrics(raw, baseline, sensitivity)
    score = compute_score(metrics)
    status = compute_status(metrics)

    output = get_tracker().update(metrics, time.monotonic())
    now_ts = _iso(_now_wall())

    session_id = payload.get("session_id")
    with _state_lock:
        active = _active_session
    if active is not None and isinstance(session_id, str) and session_id == active.session_id:
        _persist_detection(active.session_id, now_ts, status, score, result.present, metrics, output)

    return jsonify(
        {
            "ok": True,
            "present": result.present,
            "calibrated": calibrated,
            "landmarks": result.landmarks,
            "image_size": {"width": result.width, "height": result.height},
            "metric_names": list(METRIC_NAMES),
            "metrics": metrics,
            "score": score,
            "status": status,
            "alert": output.alert,
            "sit_minutes": output.sit_minutes,
            "sit_reminder": output.sit_reminder,
        }
    )


@api_bp.post("/calibrate")
def calibrate():
    """一键校准：提交 1 帧累计有效帧，满 30 帧取中位数返回基线。"""
    payload = _json_body()
    if payload is None:
        return _error("请求体必须是 JSON 对象", 400)
    calibrator = get_calibrator()
    reset = payload.get("reset") is True
    if reset:
        calibrator.reset()

    image_data = payload.get("image")
    if image_data is None:
        if reset:
            return _calibration_response(calibrator.status())
        return _error("缺少 image 字段", 400)
    if not isinstance(image_data, str) or not image_data.strip():
        return _error("image 字段必须是非空字符串", 400)
    try:
        bgr = decode_base64_image(image_data)
    except ValueError as exc:
        return _error(str(exc), 400)
    try:
        engine = get_engine()
    except FileNotFoundError as exc:
        return _error(str(exc), 503)

    result = engine.detect(bgr)
    raw = extract_raw_metrics(result.landmarks) if result.present else RawMetrics()
    return _calibration_response(calibrator.submit(raw))


@api_bp.post("/session/start")
def session_start():
    """开始一次检测会话（已有活动会话时先自动结束旧会话）。"""
    global _active_session
    payload = _json_body()
    if payload is None:
        payload = {}
    requested = payload.get("session_id")
    if requested is not None and not isinstance(requested, str):
        return _error("session_id 必须是字符串", 400)

    now_wall = _now_wall()
    started_at = _iso(now_wall)
    now_mono = time.monotonic()
    if isinstance(requested, str) and requested.strip():
        session_id = requested.strip()
    else:
        session_id = f"s_{now_wall:%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:4]}"

    try:
        db.create_session(session_id, started_at)
    except ValueError as exc:
        return _error(str(exc), 400)
    except sqlite3.Error as exc:
        return _error(f"数据库错误：{exc}", 500)

    with _state_lock:
        old = _active_session
        _active_session = _ActiveSession(session_id, now_wall, now_mono)
    if old is not None:
        try:
            db.end_session(old.session_id, started_at)
        except sqlite3.Error as exc:
            current_app.logger.warning("结束旧会话失败：%s", exc)

    get_tracker().start_session(now_mono)
    return jsonify({"ok": True, "session_id": session_id, "started_at": started_at})


@api_bp.post("/session/end")
def session_end():
    """结束当前活动会话并返回持续秒数；没有活动会话时返回空结果（不算错误）。"""
    global _active_session
    payload = _json_body()
    if payload is None:
        payload = {}
    requested = payload.get("session_id")

    with _state_lock:
        active = _active_session
    if active is None:
        return jsonify({"ok": True, "session_id": None, "duration_seconds": 0})
    if requested is not None and requested != active.session_id:
        return _error("会话不匹配", 400)

    now_wall = _now_wall()
    ended_at = _iso(now_wall)
    duration_seconds = max(0, int((now_wall - active.started_wall).total_seconds()))
    try:
        db.end_session(active.session_id, ended_at)
    except sqlite3.Error as exc:
        return _error(f"数据库错误：{exc}", 500)

    with _state_lock:
        _active_session = None
    get_tracker().end_session()
    return jsonify(
        {"ok": True, "session_id": active.session_id, "duration_seconds": duration_seconds}
    )


@api_bp.get("/stats/today")
def stats_today():
    """今日统计：检测时长、良好率、提醒次数（口径见 docs/api.md 第 2.5 节）。"""
    try:
        stats = db.get_today_stats()
    except sqlite3.Error as exc:
        return _error(f"数据库错误：{exc}", 500)
    return jsonify({"ok": True, **stats})
