"use strict";
const $ = selector => document.querySelector(selector);
const video = $("video"), overlay = $("canvas"), ctx = overlay.getContext("2d");
const frame = document.createElement("canvas"), capture = frame.getContext("2d");
const button = $("button"), message = $("#status");
const edges = [[0,7],[0,8],[7,11],[8,12],[11,12],[11,13],[13,15],
               [12,14],[14,16],[11,23],[12,24],[23,24]];
const indices = new Set(edges.flat());
let run = null, points = [];

/** 将原始归一化坐标映射到预览画布，原视频帧始终不翻转。 */
function draw() {
  const mirror = $("#mirror").checked;
  video.style.transform = mirror ? "scaleX(-1)" : "";
  const {width, height} = overlay;
  ctx.clearRect(0, 0, width, height);
  if (!$("#bones").checked || !points.length) return;
  const xy = points.map(({x,y}) => [(mirror ? 1-x : x)*width, y*height]);
  const visible = i => (points[i].visibility ?? 1) >= 0.5;
  ctx.lineWidth = 3;
  ctx.strokeStyle = "#39f1be";
  ctx.beginPath();
  for (const [a,b] of edges) {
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
    ctx.arc(...xy[i], 5, 0, 2*Math.PI);
    ctx.fill();
    ctx.stroke();
  }
}
$("#mirror").onchange = $("#bones").onchange = draw;

function show(text, list = []) {
  points = list;
  message.textContent = text;
  $("#count").textContent = list.length ? "33 / 33" : "—";
  draw();
}

/** 兼容对象和 [x,y,z,visibility] 数组，拒绝不完整的骨架。 */
function parse(data) {
  const raw = data.landmarks ?? data.data?.landmarks;
  if (data.error || data.ok === false || data.success === false)
    throw Error("检测服务返回错误");
  if (data.detected === false || raw === null || raw?.length === 0 ||
      (data.landmarks === null && raw === undefined)) return [];
  if (!Array.isArray(raw) || raw.length !== 33) throw Error("请核对关键点数量");
  return raw.map(p => {
    const {x,y,visibility} = Array.isArray(p) ? {x:p[0],y:p[1],visibility:p[3]} : p;
    if (!Number.isFinite(x) || !Number.isFinite(y)) throw Error("坐标格式错误");
    return {x,y,visibility};
  });
}

/** 串行抽帧，慢请求不堆积。 */
async function tick(session) {
  if (run !== session) return;
  const start = performance.now();
  const controller = session.controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 5000);
  let delay = 150;
  try {
    if (video.readyState < 2 || !video.videoWidth) return show("等待画面…");
    const h = Math.round(640 * video.videoHeight / video.videoWidth);
    if (frame.width !== 640 || frame.height !== h) {
      frame.width = overlay.width = 640;
      frame.height = overlay.height = h;
      $("#stage").style.aspectRatio = "640 / " + h;
    }
    capture.drawImage(video, 0, 0, 640, h);
    const response = await fetch("/api/detect", {
      method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({image:frame.toDataURL("image/jpeg", 0.7)}),
      signal:controller.signal
    });
    if (!response.ok) throw Error("HTTP " + response.status);
    const list = parse(await response.json());
    if (run === session) show(list.length ? "正在跟踪体态" : "未检测到人体，请正面入镜", list);
  } catch (err) {
    if (run === session) show((err.name === "AbortError" ? "检测超时" :
      err.name === "TypeError" ? "无法连接检测服务" : err.message) + "，正在重试");
    delay = 1100;
  } finally {
    clearTimeout(timeout);
    if (run === session) session.timer = setTimeout(() => tick(session),
      Math.max(0, delay - (performance.now()-start)));
  }
}

function stop(text = "摄像头已关闭") {
  const session = run;
  run = null;
  clearTimeout(session?.timer);
  session?.controller?.abort();
  session?.stream?.getTracks().forEach(track => track.stop());
  video.srcObject = null;
  $("#intro").hidden = false;
  button.textContent = "开启摄像头";
  button.classList.remove("active");
  show(text);
}

button.onclick = async () => {
  if (run) return stop();
  if (!navigator.mediaDevices?.getUserMedia) return stop("请使用 localhost 或 HTTPS 打开页面");
  const session = run = {};
  button.textContent = "停止检测";
  button.classList.add("active");
  show("等待摄像头授权…");
  try {
    const stream = await navigator.mediaDevices.getUserMedia({video:{facingMode:"user"},audio:false});
    if (run !== session) return stream.getTracks().forEach(track => track.stop());
    session.stream = video.srcObject = stream;
    stream.getVideoTracks()[0].onended = () => {
      if (run === session) stop("摄像头已断开");
    };
    await video.play();
    if (run !== session) return;
    $("#intro").hidden = true;
    show("正在连接检测服务…");
    tick(session);
  } catch (err) {
    if (run === session) stop(err.name === "NotAllowedError" ?
      "请在浏览器中允许摄像头访问" : "无法打开摄像头，请检查设备是否被占用");
  }
};
window.addEventListener("pagehide", () => stop());
draw();
