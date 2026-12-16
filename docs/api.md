# 「坐正」接口与体态指标草案（v0.1 · 第 1 轮）

> 负责人：成员A（组长）。状态：**第 1 轮草案**，第 2 轮初全员确认后冻结为 v1.0。
> 实现代码中的阈值/权重一律来自 `app/config.py`，本文件中的数值与之一致。

## 1. 通用约定

- 服务地址：`http://127.0.0.1:5000`，请求与响应均为 `application/json; charset=utf-8`。
- 一帧图片以 **base64** 放在 JSON 的 `image` 字段里（允许带 `data:image/jpeg;base64,` 前缀），单帧上限 5 MB。
- 所有接口统一带 `ok` 字段：`true` 表示成功；失败时 `ok=false` 且带中文 `error`，HTTP 状态码 400（请求有误）/ 413（图片过大）/ 503（模型未就绪）。
- 关键点坐标为 MediaPipe 归一化坐标：`x`、`y` 取值 0–1（原点在左上角，`y` 向下），`z` 为相对深度（越小越近），`visibility` 为可见度 0–1。**前端显示时自行做镜像翻转**，后端返回原始画面坐标。

## 2. 接口清单

| 方法 | 路径 | 说明 | 第 1 轮状态 |
|---|---|---|---|
| GET | `/api/health` | 健康检查，前端判断后端是否在线 | ✅ 已实现 |
| POST | `/api/detect` | 上传一帧，返回关键点（及第 2 轮的指标/评分/提醒） | ✅ 已实现（关键点部分） |
| POST | `/api/calibrate` | 一键校准：提交 1 帧，服务端累计 ≥30 帧取中位数后返回基线 | ⏳ 第 2 轮 |
| POST | `/api/session/start` | 开始一次检测会话 | ⏳ 第 2 轮 |
| POST | `/api/session/end` | 结束当前会话 | ⏳ 第 2 轮 |
| GET | `/api/stats/today` | 今日统计：检测时长、良好率、提醒次数 | ⏳ 第 2/3 轮 |

### 2.1 GET `/api/health`

响应：

```json
{"ok": true, "model_ready": true}
```

`model_ready=false` 表示后端在线但模型文件缺失（提示运行模型下载脚本）。

### 2.2 POST `/api/detect`

请求：

```json
{"image": "data:image/jpeg;base64,/9j/4AAQ...", "session_id": "可选，第 2 轮起用于关联会话"}
```

响应（第 1 轮实际输出）：

```json
{
  "ok": true,
  "present": true,
  "landmarks": [{"x": 0.51, "y": 0.21, "z": -0.12, "visibility": 0.99}, "...共 33 个"],
  "image_size": {"width": 640, "height": 480},
  "metric_names": ["head_forward", "torso_lean", "shoulder_tilt"],
  "metrics": null,
  "score": null,
  "status": null,
  "alert": null,
  "sit_minutes": null
}
```

- 画面中无人：`"present": false, "landmarks": []`，HTTP 仍为 200（属于正常检测结果，不是错误）。
- `landmarks` 共 33 个，下标与 MediaPipe Pose 官方一致，本项目用到的关键点：`nose=0`、`left_ear=7`、`right_ear=8`、`left_shoulder=11`、`right_shoulder=12`、`left_hip=23`、`right_hip=24`。
- 第 2 轮会把 `metrics / score / status / alert / sit_minutes` 从 `null` 填成实际值，**字段名与结构不再变化**：

```json
{
  "metrics": {
    "head_forward": {"value": 0.031, "threshold": 0.06, "bad": false},
    "torso_lean": {"value": 0.012, "threshold": 0.06, "bad": false},
    "shoulder_tilt": {"value": 0.055, "threshold": 0.04, "bad": true}
  },
  "score": 75,
  "status": "bad",
  "alert": {"active": true, "metric": "shoulder_tilt", "message": "高低肩：请调整坐姿"},
  "sit_minutes": 12
}
```

> `metrics.*.value` 为"当前值 − 校准基线值"的绝对值；未校准时基线取 0 并返回 `"calibrated": false`（第 2 轮补充字段）。

### 2.3 POST `/api/calibrate`（第 2 轮实现，先约定形态）

请求：同 `/api/detect`，外加 `{"reset": false}` 表示是否重新开始采集。

- 每次调用提交 1 帧；服务端累计有效帧，达到 **30 帧**后对三项原始指标取中位数作为基线并返回 `"done": true`。
- 响应：`{"ok": true, "done": false, "collected": 12, "required": 30}` → 采集完成后
  `{"ok": true, "done": true, "collected": 30, "required": 30, "baseline": {"head_forward": ..., "torso_lean": ..., "shoulder_tilt": ...}}`。
- 采集期间画面无人或关键点可见度不足的帧不计入。

### 2.4 POST `/api/session/start`、`/api/session/end`

- start 请求：`{"session_id": "由前端生成的字符串"}` → 返回 `{"ok": true, "session_id": "...", "started_at": "..."}`。
- end 请求：`{"session_id": "..."}` → 返回 `{"ok": true, "duration_seconds": 123}`。

### 2.5 GET `/api/stats/today`（成员 C 实现）

响应：

```json
{"ok": true, "date": "2026-12-16", "detect_seconds": 1820, "good_ratio": 0.86, "alert_count": 7}
```

- `detect_seconds`：今日累计检测时长（秒）；`good_ratio`：良好帧占比 0–1；`alert_count`：今日触发提醒次数。

## 3. 三项体态指标定义

所有指标都是**无量纲比值**，先用原始值，再与个人校准基线比较：`偏移 = |原始值 − 基线值|`，超过阈值判为不良。

| 指标 key | 中文名 | 几何定义（归一化坐标） | 第 1 轮阈值（草案） | 评分权重 |
|---|---|---|---|---|
| `head_forward` | 头前伸/低头 | `\|ear_x − shoulder_x\| / 肩宽`，其中 `ear` 为左右耳中点（7、8），`shoulder` 为左右肩中点（11、12），肩宽 = 左右肩 x 之差 | 0.06 | 40 |
| `torso_lean` | 身体前倾/驼背 | `\|shoulder_x − hip_x\| / 躯干长度`，`hip` 为左右髋中点（23、24），躯干长度 = 肩中点与髋中点的欧氏距离（`x,y` 平面内） | 0.06 | 35 |
| `shoulder_tilt` | 高低肩 | `\|left_shoulder_y − right_shoulder_y\| / 肩宽` | 0.04 | 25 |

补充说明：

1. **头前伸**：同时考虑低头——低头时鼻子到肩线的垂直距离会缩小，第 2 轮可把"鼻到肩线竖直距离 / 肩宽"作为第二分量加入 `head_forward`（权重另行确认）。本表第 1 轮先以上式为准。
2. **前倾/驼背**：只算水平偏移，不含前后深度 `z`（单目摄像头 `z` 噪声大）。
3. **高低肩**：只对正面/微侧视角有意义；使用前先校验双肩 `visibility ≥ 0.5` 且肩形水平（`1 − 肩宽/...` 不额外判断，校准时已用同一视角）。
4. 任一关键点 `visibility < 0.5` 时该帧对应指标标记为不可用，不参与校准与判定。

## 4. 评分与提醒规则（第 2 轮实现）

- **评分**：`score = max(0, 100 − Σ(不良项权重))`，良好项不扣分也不加分。
- **状态**：`status = "good"`（全部指标正常或不可用）或 `"bad"`（至少一项不良）。
- **不良提醒**：同一指标连续不良达到 **3 秒**触发一次提醒，页面高亮 + 提示音；指标恢复良好即复位计时；触发后冷却 10 秒，避免重复刷屏。
- **久坐提醒**：会话内连续坐着满 **45 分钟**提示一次（前端显示一行计时器 `sit_minutes`）。
- 灵敏度（可选，前端 localStorage）：低/中/高把阈值乘以 1.5 / 1.0 / 0.7。

## 5. 关键点连线表（前端画骨架用）

MediaPipe Pose 官方连线（下标对）：

```
(0,1)(1,2)(2,3)(3,7) (0,4)(4,5)(5,6)(6,8) (9,10)
(11,12)(11,13)(13,15)(15,17)(15,19)(15,21)(17,19)
(12,14)(14,16)(16,18)(16,20)(16,22)(18,20)
(11,23)(12,24)(23,24)(23,25)(24,26)(25,27)(27,29)(27,31)(29,31)(26,28)(28,30)(30,32)(28,32)
```

第 1 轮联调只画上半身即可：`(0,1)(1,2)(2,3)(3,7) (0,4)(4,5)(5,6)(6,8) (9,10) (11,12)(11,13)(13,15) (12,14)(14,16) (11,23)(12,24)(23,24)`。
