# 「坐正」接口与体态指标约定（v1.0 · 第 2 轮冻结）

> 负责人：成员A（组长）。**状态：2026-12-20 冻结。** 字段名与返回结构不再变化，B、C 直接按本文档开发；
> 阈值具体数值会在第 2 轮用成员 C 的测试视频微调，但**字段名、结构、判定规则不变**。
> 实现代码中的阈值/权重一律来自 `app/config.py`，本文档中的数值与之一致。

## 1. 通用约定

- 服务地址：`http://127.0.0.1:5000`，请求与响应均为 `application/json; charset=utf-8`。
- 一帧图片以 **base64** 放在 JSON 的 `image` 字段里（允许带 `data:image/jpeg;base64,` 前缀），单帧上限 5 MB。
- 所有接口统一带 `ok` 字段：`true` 表示成功；失败时 `ok=false` 且带中文 `error`，HTTP 状态码：`400` 请求有误、`413` 图片过大、`503` 模型未就绪。
- 关键点坐标为 MediaPipe 归一化坐标：`x`、`y` 取值 0–1（原点在左上角，`y` 向下），`z` 为相对深度（越小越近），`visibility` 为可见度 0–1。**后端始终返回原始画面坐标（不镜像）**，镜像翻转由前端显示时自行处理。
- 时间戳与日期均为服务器本地时间：时间戳格式 `YYYY-MM-DDTHH:MM:SS`，日期格式 `YYYY-MM-DD`。

## 2. 接口清单

| 方法 | 路径 | 说明 | 负责人 / 状态 |
|---|---|---|---|
| GET | `/api/health` | 健康检查，前端判断后端是否在线 | A · 已实现 |
| POST | `/api/detect` | 上传一帧，返回关键点、三项指标、评分、提醒、久坐 | A · 第 2 轮补全全部字段 |
| POST | `/api/calibrate` | 一键校准：逐帧提交，累计 30 帧取中位数返回基线 | A · 第 2 轮实现 |
| POST | `/api/session/start` | 开始一次检测会话 | A · 第 2 轮实现 |
| POST | `/api/session/end` | 结束当前会话 | A · 第 2 轮实现 |
| GET | `/api/stats/today` | 今日统计：检测时长、良好率、提醒次数 | C · 第 2 轮实现 |

### 2.1 GET `/api/health`

响应：

```json
{"ok": true, "model_ready": true}
```

`model_ready=false` 表示后端在线但模型文件缺失（提示运行模型下载脚本）。

### 2.2 POST `/api/detect`

请求：

```json
{
  "image": "data:image/jpeg;base64,/9j/4AAQ...",
  "session_id": "s_20261221_201503_a1b2",
  "sensitivity": "medium"
}
```

| 字段 | 必填 | 说明 |
|---|---|---|
| `image` | 是 | 单帧 JPEG/PNG 的 base64 或 data URL |
| `session_id` | 否 | 活动会话 id（`/api/session/start` 返回）。携带且匹配活动会话时，本次检测写入数据库；未开启会话时仍正常检测，但不写库、`sit_minutes` 为 0 |
| `sensitivity` | 否 | 灵敏度：`low` / `medium` / `high`，默认 `medium`。前端把用户选择存 localStorage 后每次带上即可（可选功能） |

响应（200）：

```json
{
  "ok": true,
  "present": true,
  "calibrated": true,
  "landmarks": [{"x": 0.51, "y": 0.21, "z": -0.12, "visibility": 0.99}, "…共 33 个"],
  "image_size": {"width": 640, "height": 480},
  "metric_names": ["head_forward", "torso_lean", "shoulder_tilt"],
  "metrics": {
    "head_forward":  {"value": 0.031, "threshold": 0.06, "bad": false, "available": true},
    "torso_lean":    {"value": 0.012, "threshold": 0.06, "bad": false, "available": true},
    "shoulder_tilt": {"value": 0.055, "threshold": 0.04, "bad": true,  "available": true}
  },
  "score": 75,
  "status": "bad",
  "alert": {"active": true, "triggered": false, "metric": "shoulder_tilt", "message": "高低肩：请调整坐姿"},
  "sit_minutes": 12,
  "sit_reminder": {"triggered": false, "message": null}
}
```

字段说明：

| 字段 | 类型 | 说明 |
|---|---|---|
| `present` | bool | 画面中是否检测到人。`false` 时 `landmarks` 为 `[]`，三项指标 `available=false, value=null, bad=false`，`score=100`、`status="good"` |
| `calibrated` | bool | 是否已完成过一键校准 |
| `landmarks` | array | 33 个关键点，下标与 MediaPipe Pose 官方一致；无人时为 `[]` |
| `image_size` | object | 上传图像像素宽高 |
| `metric_names` | array | 固定为 `["head_forward", "torso_lean", "shoulder_tilt"]`，也是展示顺序 |
| `metrics.<key>.value` | float 或 null | 当前相对基线的偏移量（定义见第 3 节）；不可用时为 `null` |
| `metrics.<key>.threshold` | float | 本帧生效阈值 = `app/config.py` 基准阈值 × 灵敏度倍数（low 1.5 / medium 1.0 / high 0.7），保留 4 位小数 |
| `metrics.<key>.bad` | bool | 是否判为不良（已包含校准、可用性、灵敏度判断，前端直接用） |
| `metrics.<key>.available` | bool | 本帧该指标能否计算（关键点可见度不足或肩宽/躯干过小时为 `false`） |
| `score` | int | 0–100 整数，计算规则见第 4 节 |
| `status` | string | `"good"` 或 `"bad"`（任一指标 `bad=true` 即 `"bad"`） |
| `alert` | object | 体态不良提醒状态，见下方“提醒语义” |
| `sit_minutes` | int | 当前活动会话已持续的分钟数（向下取整）；无活动会话时为 0 |
| `sit_reminder` | object | 久坐提醒：`triggered` 仅满 45 分钟的那一帧为 `true`，`message` 为提示文案（其余帧为 `null`） |

**未校准（`calibrated=false`）时**：`metrics.<key>.value` 返回原始指标值（基线按 0 处理），但三项 `bad` 一律为 `false`，`score=100`、`status="good"`，不产生体态不良提醒——前端此时应引导用户先点「一键校准」。

**提醒语义（`alert`）**：

- `active`：当前是否处于体态不良提醒状态（某指标连续不良 ≥ 3 秒后为 `true`，该指标恢复良好即复位为 `false`）。
- `triggered`：**仅首次进入提醒状态的那一帧为 `true`**，前端只在 `triggered=true` 时响一次提示音/弹高亮；提醒持续期间后续帧均为 `false`。
- `metric` / `message`：处于提醒状态时为对应指标 key 与文案（`"<指标中文名>：请调整坐姿"`），否则分别为 `null` / `null`。
- 多个指标同时超过 3 秒时，`alert` 只返回一项：已处于提醒状态的指标保持到恢复；否则取权重最高的指标（头前伸 40 > 驼背 35 > 高低肩 25）。其余指标继续各自计时。
- 防刷屏冷却：同一指标两次触发提醒的最短间隔为 10 秒（`ALERT_COOLDOWN_SECONDS`）。冷却期内该指标恢复良好，连续计时照常清零复位；再次连续不良满 3 秒时若仍在冷却期，则等到冷却结束的那一帧触发。

**久坐提醒语义（`sit_reminder`）**：按活动会话的自然持续时间计（不要求画面中一直有人）。满 45 分钟（`SIT_REMINDER_MINUTES`）的那一帧 `triggered=true`、`message="已连续坐 45 分钟，起来动一动吧"`，每个会话只触发一次；其余帧 `triggered=false, message=null`。会话结束或重新开始后重新计时。

**错误返回示例**：

```json
{"ok": false, "error": "缺少 image 字段"}
```

### 2.3 POST `/api/calibrate`

前端点「校准」后约 3 秒内逐帧（约每 100–150ms 一帧）调用本接口，每帧提交 1 张图。

请求：

```json
{"image": "data:image/jpeg;base64,/9j/4AAQ...", "reset": false}
```

| 字段 | 必填 | 说明 |
|---|---|---|
| `image` | 否 | 单帧图片；`reset=true` 且不带图片时仅清空采集进度 |
| `reset` | 否 | `true` 表示先清空当前采集进度再处理本帧（重新开始校准） |

进行中响应（200）：

```json
{
  "ok": true,
  "done": false,
  "collected": 12,
  "required": 30,
  "ignored": false,
  "warning": null,
  "baseline": null
}
```

- `ignored=true` 且 `warning` 为中文原因（如 `"画面中未检测到完整上半身，本帧未计入"`）：该帧无人或关键点可见度不足，**不计入** `collected`。
- 采集规则：每次调用提交 1 帧有效画面，累计有效帧达到 `required`（30 帧，`app/config.py` 的 `CALIBRATION_FRAMES`）后，对第 3 节的**原始量**逐项取中位数作为基线。

完成响应（200，达到 30 帧的那一帧开始）：

```json
{
  "ok": true,
  "done": true,
  "collected": 30,
  "required": 30,
  "ignored": false,
  "warning": null,
  "baseline": {
    "head_forward": 0.0521,
    "head_drop": 0.2310,
    "torso_lean": 0.0842,
    "shoulder_tilt": 0.0213
  }
}
```

- `baseline` 四个字段均为原始量中位数：`head_forward` 与 `head_drop` 共同构成头前伸/低头的基线，其余两项一一对应（见第 3 节）。
- 达到 30 帧后本轮采集结束、基线立即生效，之后的 `/api/detect` 中 `calibrated=true` 并按新基线判定。
- **重新校准**：`done=true` 之后再调用 `/api/calibrate`（不带或带 `reset`）即自动开始新一轮采集；采集途中想重来，传 `reset=true`。

### 2.4 POST `/api/session/start` 与 POST `/api/session/end`

开始会话，请求：

```json
{"session_id": "可选；不传则后端生成，格式 s_YYYYMMDD_HHMMSS_xxxx"}
```

响应：

```json
{"ok": true, "session_id": "s_20261221_201503_a1b2", "started_at": "2026-12-21T20:15:03"}
```

- 若当前已有进行中的会话，后端先自动结束旧会话（写入结束时间）再开始新会话。
- 前端进入检测页/点「开始检测」时调用 start，点「停止检测」或关闭页面（`pagehide`）时调用 end。

结束会话，请求：

```json
{"session_id": "s_20261221_201503_a1b2"}
```

响应：

```json
{"ok": true, "session_id": "s_20261221_201503_a1b2", "duration_seconds": 123}
```

- `session_id` 可省略，省略时结束当前活动会话；传了但与当前活动会话不一致返回 400。
- 当前没有活动会话时返回 `{"ok": true, "session_id": null, "duration_seconds": 0}`，不视为错误。

### 2.5 GET `/api/stats/today`（成员 C 实现）

响应：

```json
{"ok": true, "date": "2026-12-21", "detect_seconds": 1820, "good_ratio": 0.86, "alert_count": 7}
```

统计口径（冻结）：

| 字段 | 类型 | 口径 |
|---|---|---|
| `date` | string | 服务器本地日期 `YYYY-MM-DD` |
| `detect_seconds` | int | 今日（按会话 `started_at` 的本地日期）所有会话的检测时长之和，单位秒；进行中的会话算到当前时刻 |
| `good_ratio` | float | 今日 `posture_logs` 中 `status="good"` 的记录数 ÷ 今日记录总数，保留 3 位小数；今日无记录时为 `0.0` |
| `alert_count` | int | 今日 `alerts` 表中的记录条数（体态不良提醒与久坐提醒每次触发各记一条） |

## 3. 三项体态指标定义（冻结）

公共记号（均为归一化坐标，`x` 向右、`y` 向下）：

- 耳中点 `ear_mid = ((x7 + x8) / 2, (y7 + y8) / 2)`
- 肩中点 `shoulder_mid = ((x11 + x12) / 2, (y11 + y12) / 2)`
- 髋中点 `hip_mid = ((x23 + x24) / 2, (y23 + y24) / 2)`
- 肩宽 `shoulder_width = sqrt((x12 − x11)² + (y12 − y11)²)`
- 躯干长度 `torso_length = sqrt((shoulder_mid.x − hip_mid.x)² + (shoulder_mid.y − hip_mid.y)²)`

| 指标 key | 中文名 | 原始量（校准取中位数） | 偏移量 value | 基准阈值 | 评分权重 |
|---|---|---|---|---|---|
| `head_forward` | 头前伸/低头 | 前伸 `h = abs(ear_mid.x − shoulder_mid.x) / shoulder_width`；低头 `v = (shoulder_mid.y − nose.y) / shoulder_width`（校准基线记为 `b_h`、`b_v`） | `max( abs(h − b_h), max(0, b_v − v) )` | 0.06 | 40 |
| `torso_lean` | 身体前倾/驼背 | `t = abs(shoulder_mid.x − hip_mid.x) / torso_length`（基线 `b_t`） | `abs(t − b_t)` | 0.06 | 35 |
| `shoulder_tilt` | 高低肩 | `s = abs(y11 − y12) / shoulder_width`（基线 `b_s`） | `abs(s − b_s)` | 0.04 | 25 |

说明：

1. `head_forward` 由两个分量组成，取较大者作为 `value`：`abs(h − b_h)` 越大表示头越往前伸；`max(0, b_v − v)` 只在 `v` 小于基线时（鼻子离肩线更近，即低头）才计偏移，抬头/后仰不扣分。
2. 判定：`bad = calibrated and available and (value > threshold)`，即**严格大于**阈值才算不良。
3. 可用性（`available`）：对应关键点 `visibility` 均 ≥ 0.5（`MIN_LANDMARK_VISIBILITY`）且分母不过小才可计算——头前伸/高低肩需要 `shoulder_width ≥ 0.02`，躯干前倾需要 `torso_length ≥ 0.02`。需要的关键点：头前伸用 0、7、8、11、12；躯干前倾用 11、12、23、24；高低肩用 11、12。任一不满足则 `available=false`，`value=null`、`bad=false`，不参与评分与提醒计时。
4. 阈值数值（`METRIC_THRESHOLDS`）为初始值，第 2 轮用测试视频微调后以 `app/config.py` 为准，字段和公式不变。

## 4. 评分与灵敏度

- **评分**：`score = max(0, 100 − Σ(所有 bad=true 指标的权重))`；权重之和为 100（40 / 35 / 25）。未校准时固定 100。
- **状态**：`status = "bad"` 当且仅当至少一项 `bad=true`，否则 `"good"`。
- **灵敏度**：`/api/detect` 请求的 `sensitivity` 字段（`low` / `medium` / `high`）把三项基准阈值分别乘以 1.5 / 1.0 / 0.7，结果写入 `metrics.<key>.threshold` 并用于 `bad` 判定；非法取值按 `medium` 处理。

## 5. 关键点连线表（前端画骨架用）

MediaPipe Pose 官方连线（下标对）：

```text
(0,1)(1,2)(2,3)(3,7) (0,4)(4,5)(5,6)(6,8) (9,10)
(11,12)(11,13)(13,15)(15,17)(15,19)(15,21)(17,19)
(12,14)(14,16)(16,18)(16,20)(16,22)(18,20)
(11,23)(12,24)(23,24)(23,25)(24,26)(25,27)(27,29)(27,31)(29,31)(26,28)(28,30)(30,32)(28,32)
```

上半身常用连线：`(0,7)(0,8)(7,11)(8,12)(11,12)(11,13)(13,15)(12,14)(14,16)(11,23)(12,24)(23,24)`。

## 6. 版本记录

| 版本 | 日期 | 说明 |
|---|---|---|
| v0.1 | 2026-12-16 | 第 1 轮草案：接口清单、三项指标初稿、评分/提醒规则 |
| v1.0 | 2026-12-20 | 第 2 轮冻结：补全 `/api/detect` 全部字段（`calibrated`、`available`、`alert.triggered`、`sit_reminder`、`sensitivity`）；明确 `/api/calibrate` 逐帧返回与 `baseline` 四字段；明确会话接口与今日统计口径；`head_forward` 定为前伸+低头两分量；肩宽/躯干长度改为欧氏距离 |
