"use strict";
const $ = selector => document.querySelector(selector);
const video = $("video"), overlay = $("canvas"), ctx = overlay.getContext("2d");
const frame = document.createElement("canvas"), capture = frame.getContext("2d");
const mainBtn = $("#main-btn"), calibBtn = $("#calibrate"), message = $("#status");

/** 三项指标的后端字段名与页面文案，顺序与任务书 2.3 一致 */
const METRICS = [
  { key: "head_forward", label: "头前伸/低头" },
  { key: "torso_lean", label: "驼背/前倾" },
  { key: "shoulder_tilt", label: "高低肩" },
];

const edges = [[0,7],[0,8],[7,11],[8,12],[11,12],[11,13],[13,15],
               [12,14],[14,16],[11,23],[12,24],[23,24]];
const indices = new Set(edges.flat());

let run = null;          // 当前检测会话，停止后置 null
let points = [];         // 当前帧关键点
let calibrating = false; // 校准进行中，期间暂停常规检测
let lastAlertActive = false;

const soundBox = $("#sound"), mirrorBox = $("#mirror"), bonesBox = $("#bones");
soundBox.checked = localStorage.getItem("sound") !== "off";
mirrorBox.checked = localStorage.getItem("mirror") !== "off";
bonesBox.checked = localStorage.getItem("bones") !== "off";

const wait = ms => new Promise(resolve => setTimeout(resolve, ms));

/** 统一 JSON 请求，失败抛出可被上层捕获的错误 */
async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!response.ok) throw Error("HTTP " + response.status);
  return response.json();
}

/* ---------------- 骨架叠加 ---------------- */

/** 将原始归一化坐标映射到预览画布，原视频帧始终不翻转。 */
function draw() {
  const mirror = mirrorBox.checked;
  video.style.transform = mirror ? "scaleX(-1)" : "";
  const { width, height } = overlay;
  ctx.clearRect(0, 0, width, height);
  if (!bonesBox.checked || !points.length) return;
  const xy = points.map(({ x, y }) => [(mirror ? 1 - x : x) * width, y * height]);
  const visible = i => (points[i].visibility ?? 1) >= 0.5;
  ctx.lineWidth = 3;
  ctx.strokeStyle = "#39f1be";
  ctx.beginPath();
  for (const [a, b] of edges) {
    if (!visible(a) || !visible(b)) continue;
    ctx.moveTo(...xy[a]);
    ctx.lineTo(...xy[b]);
  }
  ctx.stroke();
  ctx.strokeStyle = "#075b50";
  ctx.fillStyle = "#fff";
  ctx.lineWidth = 2;
  for (const i of indices) {
    if (!visible(i)) continue;
    ctx.beginPath();
    ctx.arc(...xy[i], 5, 0, 2 * Math.PI);
    ctx.fill();
    ctx.stroke();
  }
}

/** 按当前视频帧尺寸准备离屏画布并绘制一帧 */
function drawFrame() {
  const h = Math.round(640 * video.videoHeight / video.videoWidth);
  if (frame.width !== 640 || frame.height !== h) {
    frame.width = overlay.width = 640;
    frame.height = overlay.height = h;
    $("#stage").style.aspectRatio = "640 / " + h;
  }
  capture.drawImage(video, 0, 0, 640, h);
}

/* ---------------- 后端返回字段解析 ---------------- */

/** 兼容对象和 [x,y,z,visibility] 数组；数量不符时按无人处理，不抛错。 */
function parseLandmarks(data) {
  const raw = data.landmarks ?? data.data?.landmarks;
  if (!Array.isArray(raw) || raw.length !== 33) return [];
  return raw.map(p => {
    const { x, y, visibility } = Array.isArray(p)
      ? { x: p[0], y: p[1], visibility: p[3] } : p;
    if (!Number.isFinite(x) || !Number.isFinite(y)) return { x: 0, y: 0, visibility: 0 };
    return { x, y, visibility };
  });
}

/** 单条指标归一化为 {value, bad}，兼容数组与对象两种返回 */
function normalizeMetric(v) {
  if (!v) return { value: null, bad: false };
  if (Array.isArray(v)) {
    return { value: typeof v[0] === "number" ? v[0] : null, bad: !!v[1] };
  }
  return { value: typeof v.value === "number" ? v.value : null, bad: !!v.bad };
}

/** 兼容 metrics 为数组（按顺序）或对象（按字段名）两种结构 */
function parseMetrics(data) {
  const out = {};
  const raw = data.metrics;
  if (Array.isArray(raw)) {
    METRICS.forEach((m, i) => { out[m.key] = normalizeMetric(raw[i]); });
  } else if (raw && typeof raw === "object") {
    for (const m of METRICS) out[m.key] = normalizeMetric(raw[m.key]);
  }
  return out;
}

/* ---------------- 页面渲染 ---------------- */

function renderMetrics(metrics) {
  for (const m of METRICS) {
    const el = document.querySelector(`.metric[data-key="${m.key}"]`);
    const v = metrics[m.key];
    el.classList.remove("good", "bad");
    const valueEl = el.querySelector(".m-value");
    if (!v || v.value == null) { valueEl.textContent = "—"; continue; }
    el.classList.add(v.bad ? "bad" : "good");
    valueEl.textContent = v.value.toFixed(2);
  }
}

function renderScore(score, status) {
  const el = $("#score");
  if (typeof score === "number" && Number.isFinite(score)) {
    el.textContent = Math.round(score);
    el.classList.toggle("bad", status === "bad" || score < 60);
  } else {
    el.textContent = "—";
  }
}

/** 提醒横幅：仅在由静转动的边沿播放提示音，改善后自动复位 */
function renderAlert(alert, status) {
  const active = !!(alert && (alert.active || alert.on || alert.triggered)) || status === "bad";
  const reason = alert?.reason || alert?.message || alert?.text || "";
  const banner = $("#alert");
  if (active) {
    banner.hidden = false;
    $("#alert-reason").textContent = reason || "姿势不良，请调整坐姿";
    if (!lastAlertActive) beep();
  } else {
    banner.hidden = true;
  }
  lastAlertActive = active;
}

/** 拉取今日统计，字段名做了常见别名兼容 */
async function refreshStats() {
  try {
    const s = await api("/api/stats/today");
    const minutes = s.detect_minutes ?? s.detect_duration ?? s.minutes;
    const good = s.good_rate ?? s.goodRate ?? s.good;
    const alerts = s.alert_count ?? s.alerts ?? s.alert;
    $("#stat-minutes").textContent = minutes ?? "—";
    $("#stat-good").textContent = good == null ? "—" : (good <= 100 ? Math.round(good) + "%" : good);
    $("#stat-alerts").textContent = alerts ?? "—";
  } catch {
    /* 统计接口暂不可用时保留页面原值 */
  }
}

/* ---------------- 提示音（WebAudio 实时合成，无第三方素材） ---------------- */

let audioCtx = null;
function beep() {
  if (!soundBox.checked) return;
  try {
    audioCtx ??= new (window.AudioContext || window.webkitAudioContext)();
    if (audioCtx.state === "suspended") audioCtx.resume();
    const now = audioCtx.currentTime;
    [880, 660].forEach((freq, i) => {
      const osc = audioCtx.createOscillator();
      const gain = audioCtx.createGain();
      osc.type = "sine";
      osc.frequency.value = freq;
      const t = now + i * 0.15;
      gain.gain.setValueAtTime(0, t);
      gain.gain.linearRampToValueAtTime(0.18, t + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.001, t + 0.14);
      osc.connect(gain).connect(audioCtx.destination);
      osc.start(t);
      osc.stop(t + 0.15);
    });
  } catch {
    /* 音频不可用不影响检测流程 */
  }
}

/* ---------------- 检测轮询 ---------------- */

async function tick(session) {
  if (run !== session) return;
  // 校准期间暂停常规检测，结束后由延迟的下一轮继续
  if (calibrating) {
    session.timer = setTimeout(() => tick(session), 200);
    return;
  }
  const start = performance.now();
  const controller = session.controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 5000);
  let delay = 150;
  try {
    if (video.readyState < 2 || !video.videoWidth) return setStatus("等待画面…");
    drawFrame();
    const response = await fetch("/api/detect", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        image: frame.toDataURL("image/jpeg", 0.7),
        session_id: session.sessionId ?? null,
      }),
      signal: controller.signal,
    });
    if (!response.ok) throw Error("HTTP " + response.status);
    const data = await response.json();
    if (run !== session) return;
    if (data.error || data.ok === false || data.success === false) throw Error("检测服务返回错误");

    points = parseLandmarks(data);
    renderMetrics(parseMetrics(data));
    renderScore(data.score, data.status);
    renderAlert(data.alert, data.status);
    $("#sit-minutes").textContent = (data.sit_minutes ?? 0) + " 分钟";
    $("#count").textContent = points.length ? "33 / 33" : "—";
    setStatus(points.length ? "正在跟踪体态" : "未检测到人体，请正面入镜");
    draw();
  } catch (err) {
    if (run !== session) return;
    setStatus((err.name === "AbortError" ? "检测超时" :
      err.name === "TypeError" ? "无法连接检测服务" : err.message) + "，正在重试");
    delay = 1100;
  } finally {
    clearTimeout(timeout);
    if (run === session) {
      session.timer = setTimeout(() => tick(session),
        Math.max(0, delay - (performance.now() - start)));
    }
  }
}

function setStatus(text) {
  message.textContent = text;
}

/* ---------------- 一键校准 ---------------- */

async function calibrate() {
  if (!run || calibrating) return;
  calibrating = true;
  calibBtn.disabled = true;
  const overlay = $("#calib");
  overlay.hidden = false;
  const seconds = 3;
  let remaining = seconds;
  $("#calib-dot").textContent = remaining;
  $("#calib-tip").textContent = "保持头部和双肩端正，不要移动";

  const countdown = setInterval(() => {
    remaining--;
    if (remaining > 0) $("#calib-dot").textContent = remaining;
  }, 1000);

  try {
    const start = performance.now();
    let done = null;
    // 3 秒内逐帧送校准，服务端累计 ≥30 帧取中位数后返回基线
    while (run && calibrating && performance.now() - start < seconds * 1000) {
      if (video.readyState < 2 || !video.videoWidth) { await wait(150); continue; }
      drawFrame();
      const resp = await api("/api/calibrate", {
        method: "POST",
        body: JSON.stringify({
          image: frame.toDataURL("image/jpeg", 0.7),
          session_id: run.sessionId ?? null,
        }),
      });
      if (resp.done || resp.ok || resp.baseline) { done = resp; break; }
      await wait(150);
    }
    overlay.hidden = true;
    setStatus(done?.baseline ? "校准完成，已按个人基线判断" : "校准完成");
  } catch (err) {
    overlay.hidden = true;
    setStatus("校准失败：" + (err.name === "TypeError" ? "无法连接检测服务" : err.message));
  } finally {
    clearInterval(countdown);
    calibrating = false;
    calibBtn.disabled = false;
  }
}

/* ---------------- 会话启停 ---------------- */

function stop(text = "摄像头已关闭") {
  const session = run;
  run = null;
  calibrating = false;
  clearTimeout(session?.timer);
  session?.controller?.abort();
  session?.stream?.getTracks().forEach(track => track.stop());
  video.srcObject = null;
  $("#intro").hidden = false;
  $("#alert").hidden = true;
  $("#calib").hidden = true;
  mainBtn.textContent = "开启摄像头";
  mainBtn.classList.remove("active");
  calibBtn.disabled = true;
  lastAlertActive = false;
  setStatus(text);
  api("/api/session/end", {
    method: "POST",
    body: JSON.stringify({ session_id: session?.sessionId ?? null }),
  }).catch(() => {});
  refreshStats();
}

mainBtn.onclick = async () => {
  if (run) return stop();
  if (!navigator.mediaDevices?.getUserMedia) return stop("请使用 localhost 或 HTTPS 打开页面");
  const session = run = {};
  mainBtn.textContent = "停止检测";
  mainBtn.classList.add("active");
  setStatus("等待摄像头授权…");
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "user" }, audio: false });
    if (run !== session) return stream.getTracks().forEach(track => track.stop());
    session.stream = video.srcObject = stream;
    stream.getVideoTracks()[0].onended = () => { if (run === session) stop("摄像头已断开"); };
    await video.play();
    if (run !== session) return;
    $("#intro").hidden = true;
    setStatus("正在连接检测服务…");
    try {
      const s = await api("/api/session/start", {
        method: "POST",
        body: JSON.stringify({}),
      });
      session.sessionId = s.session_id ?? s.sessionId ?? null;
    } catch {
      session.sessionId = null;
    }
    calibBtn.disabled = false;
    refreshStats();
    tick(session);
  } catch (err) {
    if (run !== session) return;
    stop(err.name === "NotAllowedError" ? "请在浏览器中允许摄像头访问" : "无法打开摄像头，请检查设备是否被占用");
  }
};

calibBtn.onclick = calibrate;

/* ---------------- 设置项持久化与联动 ---------------- */

mirrorBox.onchange = bonesBox.onchange = () => {
  localStorage.setItem("mirror", mirrorBox.checked ? "on" : "off");
  localStorage.setItem("bones", bonesBox.checked ? "on" : "off");
  draw();
};
soundBox.onchange = () => localStorage.setItem("sound", soundBox.checked ? "on" : "off");

window.addEventListener("pagehide", () => stop());
draw();
