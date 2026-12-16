# 坐正 —— 基于 MediaPipe Pose 的实时体态/坐姿健康助手

> 第 1 轮骨架（2026-12-16）。完整 README（环境要求、安装、模型下载、启动、常见问题）由成员 C 在第 2–3 轮定稿。

## 快速开始（Windows，Python 3.12）

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
# 模型：把 pose_landmarker_lite.task 放到 models/（成员 C 的 scripts/fetch_model.py 就绪前，可手动下载）
.venv\Scripts\python run.py
```

浏览器打开 <http://127.0.0.1:5000>。第 1 轮联调临时页：<http://127.0.0.1:5000/demo>。

## 目录结构

```
posture-coach/
├─ app/                    # Flask 后端
│  ├─ __init__.py          # 应用工厂（成员A）
│  ├─ config.py            # 阈值、权重、端口等配置（成员A）
│  ├─ pose_engine.py       # PoseLandmarker 封装（成员A）
│  ├─ routes.py            # REST 路由（成员A）
│  ├─ metrics.py           # 三项体态指标（成员A，第 2 轮）
│  ├─ baseline.py          # 一键校准（成员A，第 2 轮）
│  ├─ scoring.py           # 评分（成员A，第 2 轮）
│  ├─ tracker.py           # 不良/久坐计时（成员A，第 2 轮）
│  └─ db.py                # SQLite 存取 + 今日统计（成员C）
├─ web/                    # 单页面前端（成员B）
├─ scripts/                # check_pose.py（A3 验证）、fetch_model.py（成员C）
├─ models/                 # .task 模型（不入库）
├─ tests/                  # 冒烟测试 + 第 1 轮联调演示页
├─ docs/                   # api.md、参考记录.md、报告、截图、演示视频
├─ data/                   # posture.db（不入库）
├─ requirements.txt
└─ run.py                  # 入口：python run.py → http://127.0.0.1:5000
```

## 文档

- 接口与指标草案：[`docs/api.md`](docs/api.md)
- 参考项目登记：[`docs/参考记录.md`](docs/参考记录.md)

## 说明

- mediapipe 自 1.0 起移除了 `mp.solutions`，本项目统一使用 Tasks API 的 `PoseLandmarker` + `pose_landmarker_lite.task`。
- 请使用虚拟环境，避免与全局 Python 的 `opencv-python-headless` 冲突。
