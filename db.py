"""SQLite 存取与今日统计（成员C，任务 C2 / C3）。

第 1 轮（C2）：三张表（sessions 会话、posture_logs 检测记录、alerts 提醒）的建表与写入函数。
第 2 轮（C3）：今日统计函数 get_today_stats；对外接口为 app/routes.py 的 GET /api/stats/today。
表结构与字段口径与 docs/api.md v1.0 对齐；数据库文件默认在 data/posture.db（不入库）。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

from . import config

# 指标列名（与 docs/api.md 的 metrics key 一致）
METRIC_KEYS: tuple[str, ...] = ("head_forward", "torso_lean", "shoulder_tilt")
# 提醒类型：体态不良提醒 / 久坐提醒
ALERT_KINDS: tuple[str, ...] = ("posture", "sit")

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS sessions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id  TEXT NOT NULL UNIQUE,
    started_at  TEXT NOT NULL,
    ended_at    TEXT
);

CREATE TABLE IF NOT EXISTS posture_logs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id    TEXT NOT NULL,
    ts            TEXT NOT NULL,
    status        TEXT NOT NULL CHECK (status IN ('good', 'bad')),
    score         INTEGER NOT NULL,
    present       INTEGER NOT NULL DEFAULT 1,
    head_forward  REAL,
    torso_lean    REAL,
    shoulder_tilt REAL
);

CREATE TABLE IF NOT EXISTS alerts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id  TEXT,
    ts          TEXT NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN ('posture', 'sit')),
    metric      TEXT,
    message     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_posture_logs_ts ON posture_logs (ts);
CREATE INDEX IF NOT EXISTS idx_posture_logs_session ON posture_logs (session_id);
CREATE INDEX IF NOT EXISTS idx_alerts_ts ON alerts (ts);
"""


def _resolve_db_path(db_path: Path | str | None) -> Path:
    """把可选的 db_path 参数归一化为 Path；None 时使用 config.DB_PATH。"""
    return config.DB_PATH if db_path is None else Path(db_path)


def get_connection(db_path: Path | str | None = None) -> sqlite3.Connection:
    """打开数据库连接（自动创建 data 目录并确保表已建好）。

    参数:
        db_path: 数据库文件路径，默认 config.DB_PATH（data/posture.db）。
    返回:
        sqlite3.Connection，row_factory 已设为 sqlite3.Row；调用方负责关闭。
    """
    path = _resolve_db_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA_SQL)
    return conn


def init_db(db_path: Path | str | None = None) -> None:
    """显式初始化数据库（建表建索引）；表已存在时无副作用。"""
    conn = get_connection(db_path)
    conn.close()


def create_session(
    session_id: str,
    started_at: str,
    db_path: Path | str | None = None,
) -> None:
    """插入一条新会话记录。

    参数:
        session_id: 会话唯一 id（由后端或前端生成）。
        started_at: 开始时间，格式 YYYY-MM-DDTHH:MM:SS（本地时间）。
        db_path: 可选数据库路径，默认 config.DB_PATH。
    异常:
        ValueError: session_id 已存在时抛出。
    """
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO sessions (session_id, started_at) VALUES (?, ?)",
                (session_id, started_at),
            )
    except sqlite3.IntegrityError as exc:
        raise ValueError(f"会话已存在：{session_id}") from exc
    finally:
        conn.close()


def end_session(
    session_id: str,
    ended_at: str,
    db_path: Path | str | None = None,
) -> bool:
    """写入会话结束时间。

    参数:
        session_id: 要结束的会话 id。
        ended_at: 结束时间，格式 YYYY-MM-DDTHH:MM:SS（本地时间）。
        db_path: 可选数据库路径，默认 config.DB_PATH。
    返回:
        成功更新活动会话返回 True；会话不存在或已结束返回 False。
    """
    conn = get_connection(db_path)
    try:
        with conn:
            cur = conn.execute(
                "UPDATE sessions SET ended_at = ? WHERE session_id = ? AND ended_at IS NULL",
                (ended_at, session_id),
            )
        return cur.rowcount > 0
    finally:
        conn.close()


def insert_posture_log(
    session_id: str,
    ts: str,
    status: str,
    score: int,
    present: bool = True,
    metrics: Mapping[str, float | None] | None = None,
    db_path: Path | str | None = None,
) -> int:
    """插入一条检测记录（posture_logs）。

    参数:
        session_id: 所属会话 id。
        ts: 检测时间，格式 YYYY-MM-DDTHH:MM:SS（本地时间）。
        status: "good" 或 "bad"。
        score: 0–100 的健康评分。
        present: 画面中是否检测到人。
        metrics: 三项指标当前值（键为 head_forward / torso_lean / shoulder_tilt，缺省记 NULL）。
        db_path: 可选数据库路径，默认 config.DB_PATH。
    返回:
        新记录的自增主键 id。
    异常:
        ValueError: status 不是 good/bad，或 metrics 中出现未知指标名时抛出。
    """
    if status not in ("good", "bad"):
        raise ValueError(f"status 只能是 'good' 或 'bad'，收到：{status!r}")
    values = dict.fromkeys(METRIC_KEYS, None)
    if metrics is not None:
        unknown = set(metrics) - set(METRIC_KEYS)
        if unknown:
            raise ValueError(f"未知的指标名：{sorted(unknown)}")
        values.update({k: metrics.get(k) for k in METRIC_KEYS})
    conn = get_connection(db_path)
    try:
        with conn:
            cur = conn.execute(
                "INSERT INTO posture_logs "
                "(session_id, ts, status, score, present, head_forward, torso_lean, shoulder_tilt) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    session_id,
                    ts,
                    status,
                    int(score),
                    1 if present else 0,
                    values["head_forward"],
                    values["torso_lean"],
                    values["shoulder_tilt"],
                ),
            )
        return int(cur.lastrowid)
    finally:
        conn.close()


def insert_alert(
    ts: str,
    kind: str,
    message: str,
    session_id: str | None = None,
    metric: str | None = None,
    db_path: Path | str | None = None,
) -> int:
    """插入一条提醒记录（alerts），体态不良提醒与久坐提醒都用这张表。

    参数:
        ts: 触发时间，格式 YYYY-MM-DDTHH:MM:SS（本地时间）。
        kind: 提醒类型，"posture"（体态不良）或 "sit"（久坐）。
        message: 提醒文案。
        session_id: 所属会话 id，可为 None。
        metric: 体态提醒对应的指标 key（久坐提醒为 None）。
        db_path: 可选数据库路径，默认 config.DB_PATH。
    返回:
        新记录的自增主键 id。
    异常:
        ValueError: kind 不是 posture/sit 时抛出。
    """
    if kind not in ALERT_KINDS:
        raise ValueError(f"kind 只能是 'posture' 或 'sit'，收到：{kind!r}")
    conn = get_connection(db_path)
    try:
        with conn:
            cur = conn.execute(
                "INSERT INTO alerts (session_id, ts, kind, metric, message) VALUES (?, ?, ?, ?, ?)",
                (session_id, ts, kind, metric, message),
            )
        return int(cur.lastrowid)
    finally:
        conn.close()


def get_today_stats(
    date: str | None = None,
    db_path: Path | str | None = None,
) -> dict[str, object]:
    """统计指定日期（默认今天，服务器本地时间）的检测时长、良好率与提醒次数。

    口径见 docs/api.md v1.0 第 2.5 节：
    - detect_seconds：当日（按 started_at 本地日期）所有会话时长之和（秒），进行中的算到当前；
    - good_ratio：当日 posture_logs 中 status="good" 占比，保留 3 位小数，无记录为 0.0；
    - alert_count：当日 alerts 表记录数（体态提醒与久坐提醒都计入）。

    参数:
        date: 日期字符串 YYYY-MM-DD；None 表示今天。
        db_path: 可选数据库路径，默认 config.DB_PATH。
    返回:
        含 date / detect_seconds / good_ratio / alert_count 的字典。
    """
    today = datetime.now().strftime("%Y-%m-%d") if date is None else date
    now = datetime.now()
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            "SELECT started_at, ended_at FROM sessions WHERE substr(started_at, 1, 10) = ?",
            (today,),
        ).fetchall()
        detect_seconds = 0
        for row in rows:
            try:
                start = datetime.fromisoformat(row["started_at"])
                end = now if row["ended_at"] is None else datetime.fromisoformat(row["ended_at"])
            except (TypeError, ValueError):
                continue
            detect_seconds += max(0, int((end - start).total_seconds()))

        counts = conn.execute(
            "SELECT COUNT(*) AS total, "
            "COALESCE(SUM(CASE WHEN status = 'good' THEN 1 ELSE 0 END), 0) AS good "
            "FROM posture_logs WHERE substr(ts, 1, 10) = ?",
            (today,),
        ).fetchone()
        total = int(counts["total"])
        good = int(counts["good"])
        good_ratio = round(good / total, 3) if total else 0.0

        alert_row = conn.execute(
            "SELECT COUNT(*) AS n FROM alerts WHERE substr(ts, 1, 10) = ?", (today,)
        ).fetchone()
        return {
            "date": today,
            "detect_seconds": int(detect_seconds),
            "good_ratio": good_ratio,
            "alert_count": int(alert_row["n"]),
        }
    finally:
        conn.close()
