# 坐正 · 基于 MediaPipe Pose 的实时体态健康助手

用电脑摄像头实时检测坐姿：识别**头前伸/低头、身体前倾/驼背、高低肩**三项体态指标，给出健康评分，支持**一键校准**、不良姿势提醒、久坐提醒与今日统计。

- 技术栈：Python 3.12+ · Flask · MediaPipe Tasks（PoseLandmarker lite）· 原生 HTML / CSS / JavaScript
- 接口约定：[`docs/api.md`](docs/api.md)（v1.0，已冻结）
- 当前状态：第 3 轮可运行版（2026-12-28）

---

## 功能一览

| 功能 | 说明 |
|---|---|
| 实时检测 | 摄像头约每 150 ms 抽一帧（640 宽 JPEG）发送到本机 `/api/detect`；返回 33 个关键点并在 Canvas 上绘制上半身骨架。可切换「镜像预览」「显示骨架」 |
| 三项体态指标 | 头前伸/低头、身体前倾/驼背、高低肩。每项显示当前偏移值与状态（绿=良好，红=不良）；**未校准前请先点「一键校准」** |
| 健康评分 | 100 分起，按不良项权重扣分：头前伸/低头 40、身体前倾/驼背 35、高低肩 25，最低 0 分 |
| 一键校准 | 点击后按提示端坐，逐帧采集 **30 帧**有效画面，取四项原始量的中位数作为**个人基线**；之后按相对基线的偏移判定 |
| 体态提醒 | 同一指标**连续不良 ≥ 3 秒**才提醒一次：页面横幅高亮 + 提示音；恢复良好后自动复位。同一指标两次提醒至少间隔 10 秒；可静音 |
| 久坐提醒 | 活动会话持续满 **45 分钟**提醒一次（按会话自然时间计） |
| 今日统计 | 检测时长、良好率、提醒次数三张卡片，数据来自 `GET /api/stats/today` |
| 本地存储 | SQLite：`data/posture.db`（会话、检测记录、提醒）；**不保存图片** |

> 计时常量、阈值、权重都在 [`app/config.py`](app/config.py)，改完重启服务生效。

---

## 环境要求

- **操作系统**：Windows 10 / 11（本项目在 Windows 上开发与实测）
- **Python**：3.12 及以上（推荐 3.12；3.13.7 已实测通过），自带 pip
- **浏览器**：较新的 Edge 或 Chrome（需要 `getUserMedia` 摄像头权限）
- **摄像头**：1 个（笔记本自带即可），另需网络完成首次安装
- **磁盘**：虚拟环境与依赖约几百 MB，模型约 5.5 MB

> 摄像头页面只能运行在 `http://localhost` / `http://127.0.0.1` 这类安全上下文；直接双击 `web/index.html` 无法调用摄像头。

---

## 快速开始

在项目根目录（`posture-coach-main`，即含 `run.py` 的目录）打开 PowerShell：

```powershell
# 1) 创建虚拟环境（只需一次）
python -m venv .venv

# 2) 安装依赖（只需一次）
.venv\Scripts\python.exe -m pip install -r requirements.txt

# 3) 一键启动（缺模型会自动下载，随后自动打开浏览器）
.venv\Scripts\python.exe run.py
```

看到 `服务地址：http://127.0.0.1:5000/` 后，浏览器会自动打开；没有自动打开就手动访问 <http://127.0.0.1:5000/>。

> 也可以先执行 `.venv\Scripts\Activate.ps1` 激活虚拟环境，之后直接运行 `python run.py`。若 PowerShell 禁止运行脚本，**不用激活**，继续用上面的 `.venv\Scripts\python.exe` 写法即可。

### 首次使用流程

1. 点击 **开启摄像头**，允许浏览器访问摄像头（只需授权一次）。
2. 坐正，让**头部、双肩和髋部**完整出现在画面里；光线充足、不要背光。
3. 点击 **一键校准**，保持端正坐姿，按页面倒计时/采集进度等 30 帧有效画面采集完成。
4. 正常活动，右侧三盏指标灯、健康评分实时变化；某指标连续不良 3 秒会出现提醒横幅并响提示音。
5. 点 **停止检测** 结束本次会话，今日统计随即更新。

### 模型下载（通常不用手动）

`run.py` 会检查 `models/pose_landmarker_lite.task`，不存在或不完整时自动运行下载逻辑。也可以手动执行：

```powershell
.venv\Scripts\python.exe scripts\fetch_model.py          # 已存在且完整则跳过
.venv\Scripts\python.exe scripts\fetch_model.py --force  # 强制重新下载
```

- 来源（MediaPipe 官方）：
  `https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task`
- 完整文件大小：**5,777,746 字节**（约 5.5 MB）
- SHA-256：`59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a`
- 下载脚本会按 Content-Length + SHA-256 校验；残缺文件自动删除并重试（最多 3 次）。
- 模型与 `data/` 已在 `.gitignore` 中，**不纳入 git**；换电脑后重新下载即可。

### `run.py` 支持的参数

```powershell
.venv\Scripts\python.exe run.py --help          # 查看参数
.venv\Scripts\python.exe run.py --no-browser    # 不自动打开浏览器
.venv\Scripts\python.exe run.py --port 5001     # 换端口（5000 被占用时）
.venv\Scripts\python.exe run.py --host 0.0.0.0  # 允许局域网访问（注意：http 访问时摄像头可能不可用）
```

`run.py` 做三件事：① 确认依赖；② 检查端口是否被占用；③ 确认模型（缺失/损坏自动下载）→ 启动 Flask，**等服务真正在监听后**才打开浏览器。

---

## 目录结构

```
posture-coach-main/
├─ app/                    # Flask 后端
│  ├─ __init__.py          # 应用工厂、静态页面与 /demo 托管
│  ├─ config.py            # 路径、阈值、权重、灵敏度、计时常量
│  ├─ pose_engine.py       # PoseLandmarker 封装、base64 解码
│  ├─ routes.py            # REST 接口（见 docs/api.md）
│  ├─ metrics.py           # 三项体态指标（原始量、可用性、偏移、判定）
│  ├─ baseline.py          # 一键校准（30 帧中位数基线）
│  ├─ scoring.py           # 健康评分与整体状态
│  ├─ tracker.py           # 连续 3 秒提醒、冷却、久坐 45 分钟
│  └─ db.py                # SQLite 三张表、写入函数、今日统计
├─ web/                    # 单页面前端（index.html / app.js / style.css）
├─ scripts/
│  ├─ check_pose.py        # 用一张图片或摄像头验证 PoseLandmarker
│  └─ fetch_model.py       # 下载并校验 pose_landmarker_lite.task
├─ tests/                  # 冒烟测试（见下）与第 1 轮联调页 detect_demo.html
├─ docs/
│  ├─ api.md               # 接口与指标约定 v1.0（冻结）
│  ├─ 参考记录.md           # 参考思路登记
│  └─ 试用问题清单.md        # C5：按 README 走查发现的问题
├─ models/                 # pose_landmarker_lite.task（不入库）
├─ data/                   # posture.db（不入库，运行后生成）
├─ requirements.txt
├─ run.py                  # 一键启动入口
└─ README.md
```

---

## 接口与三项指标（摘要）

完整字段、返回结构、错误码、提醒语义见 [`docs/api.md`](docs/api.md) v1.0。

| 方法 | 路径 | 作用 |
|---|---|---|
| GET | `/api/health` | 健康检查；`model_ready` 表示模型是否已就绪 |
| POST | `/api/detect` | 提交一帧 base64 图片，返回关键点、三项指标、评分、提醒、久坐状态；可带 `session_id`、`sensitivity` |
| POST | `/api/calibrate` | 逐帧提交校准画面，累计 30 帧有效帧后返回 `baseline` 四字段；`reset:true` 重新开始 |
| POST | `/api/session/start` | 开始检测会话（返回 `session_id`、`started_at`） |
| POST | `/api/session/end` | 结束会话（返回 `duration_seconds`） |
| GET | `/api/stats/today` | 今日统计：`date`、`detect_seconds`、`good_ratio`、`alert_count` |

三项指标（均为归一化坐标下的无量纲比值，相对个人校准基线，**严格大于阈值**才判不良）：

| key | 中文名 | 原始量 | 初始阈值 | 评分权重 |
|---|---|---|---|---|
| `head_forward` | 头前伸/低头 | 前伸 `|耳中点.x−肩中点.x|/肩宽` 与 低头 `(肩中点.y−鼻.y)/肩宽` 相对基线的偏移取较大者 | 0.06 | 40 |
| `torso_lean` | 身体前倾/驼背 | `|肩中点.x−髋中点.x|/躯干长度` 相对基线的偏移 | 0.06 | 35 |
| `shoulder_tilt` | 高低肩 | `|左肩.y−右肩.y|/肩宽` 相对基线的偏移 | 0.04 | 25 |

- 评分 `score = max(0, 100 − Σ 不良项权重)`；任一指标 `bad=true` 时 `status="bad"`。
- 请求里的可选 `sensitivity`：`low / medium / high` 分别把基准阈值乘以 1.5 / 1.0 / 0.7；非法值按 `medium`。
- 可见度不足或肩宽/躯干长度过小时该指标 `available=false`，不参与评分与提醒。
- 阈值初始值、权重、几何下限等全部集中在 `app/config.py`，前端不写死数值。

---

## 测试

在项目根目录执行（多数测试使用临时数据库或假引擎，不碰 `data/posture.db`）：

```powershell
.venv\Scripts\python.exe tests\smoke_db.py           # C2：三张表建表与写入
.venv\Scripts\python.exe tests\smoke_stats.py        # C3：今日统计口径（跨天/进行中/良好率/提醒数/接口）
.venv\Scripts\python.exe tests\smoke_fetch_model.py  # C1：模型下载完整性校验与重试（离线假响应）
.venv\Scripts\python.exe tests\smoke_round2.py       # A5–A10：指标、校准、评分、提醒、接口端到端（假引擎）
.venv\Scripts\python.exe tests\smoke_detect.py       # 真实模型 + 真实引擎；无人画面与错误分支（需先有模型）
.venv\Scripts\python.exe tests\smoke_run.py          # C6：run.py 的参数、端口检测、就绪后再开浏览器（不启动服务）
.venv\Scripts\ruff.exe check .                       # 代码风格检查
```

- `smoke_detect.py 有人照片.jpg` 可以额外验证“真人照片 → 33 个关键点”。
- 想手工验证模型：`.venv\Scripts\python.exe scripts\check_pose.py 照片.jpg`。
- 第 1 轮联调页：启动后访问 <http://127.0.0.1:5000/demo>（只用于验证后端，正式页面是 `/`）。

---

## 常见问题（FAQ）

### 安装 / 启动

**Q1：`python` 不是内部或外部命令，或版本低于 3.12？**
安装 Python 3.12（<https://www.python.org/downloads/>），安装时勾选 **Add python.exe to PATH**。装了多个版本可以用 `py -3.12 -m venv .venv` 指定版本。装完重新打开 PowerShell。

**Q2：`pip install -r requirements.txt` 很慢或超时？**
换国内镜像，例如：
```powershell
.venv\Scripts\python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
```
确保用的是虚拟环境里的 pip（`.venv\Scripts\python.exe -m pip`），不要装到全局 Python。

**Q3：PowerShell 报“无法加载文件 …Activate.ps1，因为在此系统上禁止运行脚本”？**
不用激活。所有命令直接写成 `.venv\Scripts\python.exe ...` 即可（本 README 都用这种写法）。也可临时 `Set-ExecutionPolicy -Scope Process Bypass` 后再 `Activate.ps1`。

**Q4：出现 `ModuleNotFoundError: No module named 'flask'`（或 mediapipe / cv2）？**
没装依赖，或者用了系统 Python 而不是虚拟环境。执行：
```powershell
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe run.py
```

**Q5：`python run.py` 提示“端口 5000 已被占用”？**
关掉占用端口的程序，或换端口：`.venv\Scripts\python.exe run.py --port 5001`，然后访问 <http://127.0.0.1:5001/>。查看占用：`netstat -ano | findstr :5000`。

**Q6：启动后浏览器显示“无法访问此网站 / 连接被拒绝”？**
确认 PowerShell 窗口还开着且出现 `Running on http://127.0.0.1:5000`；稍等几秒再刷新。若用了 `--port`，地址里的端口要一致。`run.py` 会等端口就绪后才自动打开浏览器。

### 模型

**Q7：模型下载失败、很慢，或提示“模型下载不完整”？**
先确认能正常上网。脚本每次下载都会校验，失败会自动重试 3 次；仍不行就重跑：
```powershell
.venv\Scripts\python.exe scripts\fetch_model.py --force
```
需要代理时先设置 `$env:HTTPS_PROXY="http://127.0.0.1:端口"`；若是本机代理不稳定，可尝试 `$env:NO_PROXY='*'` 绕过代理后重试。也可以手动下载上面的官方 URL，把文件名保持为 `pose_landmarker_lite.task` 放进 `models\`（应为 5,777,746 字节）。

**Q8：`/api/health` 里 `model_ready:false`，或页面提示 “HTTP 503”/“模型未就绪”？**
说明 `models\pose_landmarker_lite.task` 缺失或不完整。运行 `.venv\Scripts\python.exe scripts\fetch_model.py`，再重启 `run.py`。

**Q9：报错 `Unable to open file at …pose_landmarker_lite.task`（路径里带中文）？**
旧版 `app/pose_engine.py` 用文件路径加载模型，MediaPipe 的 C++ 层在 Windows 上打不开含中文的路径。更新到最新代码（已改为把模型字节喂给 `model_asset_buffer`）；临时也可把整个项目挪到纯英文路径。

### 摄像头与检测

**Q10：打不开摄像头，提示“请使用 localhost 或 HTTPS 打开页面”？**
必须通过 `run.py` 启动后访问 <http://127.0.0.1:5000/>；不能直接双击打开 `web/index.html`，也不要用 `http://局域网IP:5000`（非 HTTPS）。在浏览器地址栏左侧允许摄像头权限。检查“设置 → 隐私和安全性 → 相机”是否允许浏览器访问，并确认摄像头没被其他程序占用。

**Q11：一直显示“未检测到人体，请正面入镜”？**
让**头部、双肩、双髋**完整入镜，距离摄像头约一臂远，光线充足、避免背光；摄像头不要被遮挡。画面里人太多（>1 人）时只会跟踪其中一个。

**Q12：三项指标一直是 `—` 或没有状态？**
未校准时页面可能提示先校准：请点 **一键校准**，端坐并保持 3 秒左右，直到提示采集到 30 帧、显示校准完成。之后指标才会按个人基线判定红/绿。

**Q13：校准一直提示“画面中未检测到完整上半身，本帧未计入”？**
校准时需要**鼻、双耳、双肩、双髋**都可见（关键点可见度 ≥ 0.5）且肩宽、躯干长度足够大。坐直、让上半身完整入镜、不要离得太近/太远，等页面倒计时结束后重新点「一键校准」。

**Q14：没有提醒声音？**
先确认页面上的「提示音」开关是打开的（静音设置会存入浏览器 localStorage）。浏览器要求先点击过页面才能播放声音：点过「开启摄像头」后即可。还要检查系统音量和静音。提醒只在后端 `alert.triggered=true` 的那一帧响一次；姿势改善后横幅会自动消失。

**Q15：为什么身体不良没有立刻响提醒？**
按约定，同一指标要**连续不良 ≥ 3 秒**才会触发；中间恢复良好会重新计时；同一指标两次触发至少间隔 10 秒。这是防抖设计，不是故障。久坐提醒要等活动会话满 45 分钟。

### 数据与统计

**Q16：今日统计一直是 0 或不更新？**
统计按**服务器本地日期**：检测时长按会话 `started_at` 的日期归日，进行中的会话算到当前时刻；良好率只在有检测记录后才有值；提醒次数来自当日 `alerts` 表。要点 **开启摄像头** 让会话成功开始（`/api/session/start`），再点 **停止检测** 结束会话，页面会刷新统计。跨过零点后请重新开始检测；第一天没到 24 点结束的会话只算在开始那天。

**Q17：怎么清空今日统计 / 重新开始？**
先按 Ctrl+C 停掉服务，再删除 `data\posture.db`，重新运行 `run.py` 会自动建新库。注意这会清空**全部**历史记录，不只是今天。

**Q18：检测卡顿、电脑风扇很响？**
推理在 CPU 上跑（lite 模型）。关掉其他占用摄像头的程序/多余标签页；一般笔记本可流畅运行。若还是卡，可把 `web/app.js` 里的抽帧间隔 150ms 调大，但不要低于约 100ms（否则请求会堆积）。不要同时开多个页面对同一服务做检测。

**Q19：屏幕上一直是旧界面，没有指标灯 / 评分 / 校准按钮？**
确认你的 `web/app.js`、`web/index.html`、`web/style.css` 是最新版（含 B3–B6 前端），然后按 **Ctrl+F5** 强制刷新，清掉浏览器缓存。老的第 1 轮页面只有摄像头和骨架。

**Q20：能改判定阈值、权重、端口吗？**
都在 `app/config.py`：`METRIC_THRESHOLDS`（基准阈值）、`SENSITIVITY_FACTORS`、`SCORE_WEIGHTS`、`ALERT_HOLD_SECONDS`、`ALERT_COOLDOWN_SECONDS`、`SIT_REMINDER_MINUTES`、`CALIBRATION_FRAMES`、`HOST`/`PORT` 等。改完重启服务。接口字段与结构（`docs/api.md` v1.0）不随阈值改变。

---

## 数据、隐私与已知限制

- 画面只在内存中解码/推理，**不落盘**；SQLite 中保存会话时间、每帧状态/评分/三项指标值、提醒记录。
- 仅面向日常坐姿提醒，不是医疗诊断设备；阈值与灵敏度仍需用真实场景微调。
- 只跟踪 1 人、上半身场景；须在光线良好、遮挡少时使用。
- 浏览器摄像头权限在 `localhost` / `127.0.0.1` 才可用。

---

## 文档与版本

- [`docs/api.md`](docs/api.md)：接口、指标定义、评分/灵敏度、提醒语义、今日统计口径（v1.0 冻结）
- [`docs/参考记录.md`](docs/参考记录.md)：参考思路登记（未复制参考仓库代码/素材）
- [`docs/试用问题清单.md`](docs/试用问题清单.md)：C5 按 README 走查的问题记录

| 轮次 | 内容 |
|---|---|
| 第 1 轮 | 项目骨架、摄像头抽帧 + 骨架叠加、PoseLandmarker 最小闭环 |
| 第 2 轮 | 三项指标、校准、评分、连续 3 秒/久坐提醒、会话与今日统计；前端指标灯、评分、校准引导、提醒 |
| 第 3 轮 | README 定稿、`run.py` 一键启动、今日统计边界测试、下载完整性校验、中文路径兼容、试用问题清单 |
