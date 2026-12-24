# web/ 前端说明（成员B · 第二阶段 B3–B6）

## 本轮完成的任务编号

- **B3** 三项指标状态灯：头前伸/低头、驼背/前倾、高低肩，绿灯=良好，红灯=不良，右侧显示当前指标值。
- **B4** 健康评分显示 + 今日统计三张卡片（检测时长 / 良好率 / 提醒次数）。
- **B5** 一键校准：点击后 3 秒倒计时遮罩，逐帧送 `/api/calibrate`，完成后给出成功反馈。
- **B6** 提醒横幅：后端判定不良时高亮提示，边沿触发一次提示音（WebAudio 实时合成，无第三方音频素材），改善后自动复位；提供提示音静音开关。

## 与后端（成员A）对齐的接口契约

前端按任务书 2.4 节调用，字段名做了常见别名兼容，后端返回缺字段时页面保持中性、不白屏。

### POST /api/detect
请求：`{ image: <base64 jpeg dataURL>, session_id: <string|null> }`

返回（任一缺省均可）：

| 字段 | 类型 | 说明 |
|---|---|---|
| `landmarks` | 数组，33 项 | 关键点，兼容对象 `{x,y,visibility}` 或数组 `[x,y,z,visibility]` |
| `metrics` | 对象或数组 | 三项指标；对象用字段名 `head_forward` / `torso_lean` / `shoulder_tilt`，每项 `{value, bad}`；数组按上述顺序 |
| `score` | number | 0–100 健康评分 |
| `status` | `"good" / "bad"` | 整体状态 |
| `alert` | 对象 | `{active, reason}`（兼容 `on/triggered`、`message/text`）；是否触发提醒及原因 |
| `sit_minutes` | number | 久坐分钟数 |

### POST /api/calibrate
请求：`{ image, session_id }`。逐帧提交，服务端累计 ≥30 帧取中位数。
返回：`{ done: true, baseline: {...} }`（兼容 `ok`、`baseline` 字段）；未完成时可不返回或返回 `{done:false}`。

### POST /api/session/start
返回：`{ session_id }`（兼容 `sessionId`）。

### POST /api/session/end
请求：`{ session_id }`。

### GET /api/stats/today
返回：`{ detect_minutes, good_rate, alert_count }`（兼容 `detect_duration/minutes`、`goodRate/good`、`alerts/alert`）。

## 提示音说明

提示音由浏览器 WebAudio 振荡器现场合成（880Hz→660Hz 两短音），未使用任何外部音频文件，不涉及素材版权。静音状态和镜像/骨架开关存入浏览器 localStorage。若后续老师要求提交素材文件，可把提示音放到 `assets/sounds/` 并在 `app.js` 的 `beep()` 中改为 `<audio>` 播放。

## 本地查看

由后端 `python run.py` 启动后访问 `http://127.0.0.1:5000`（摄像头需要 localhost 或 HTTPS 安全上下文）。单独双击 HTML 文件无法调起摄像头。
