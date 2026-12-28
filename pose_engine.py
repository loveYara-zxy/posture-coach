"""MediaPipe PoseLandmarker 封装：模型加载、图片解码、33 关键点提取。

第 1 轮先实现 /api/detect 所需的最小闭环（IMAGE 模式逐帧推理），
第 2 轮（任务 A5）在此基础上补充稳定性与异常处理细节。
"""

from __future__ import annotations

import base64
import binascii
import re
import threading
from dataclasses import dataclass
from pathlib import Path

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import BaseOptions, vision

from . import config

# 前端传来的 base64 可能带 data URL 前缀：data:image/jpeg;base64,xxxx
_DATA_URL_RE = re.compile(r"^data:image/[a-zA-Z0-9.+-]+;base64,")

LANDMARK_NAMES: list[str] = [
    "nose", "left_eye_inner", "left_eye", "left_eye_outer",
    "right_eye_inner", "right_eye", "right_eye_outer",
    "left_ear", "right_ear", "mouth_left", "mouth_right",
    "left_shoulder", "right_shoulder", "left_elbow", "right_elbow",
    "left_wrist", "right_wrist", "left_pinky", "right_pinky",
    "left_index", "right_index", "left_thumb", "right_thumb",
    "left_hip", "right_hip", "left_knee", "right_knee",
    "left_ankle", "right_ankle", "left_heel", "right_heel",
    "left_foot_index", "right_foot_index",
]
"""PoseLandmarker 的 33 个关键点名称，顺序与 MediaPipe 官方定义一致。"""


@dataclass
class PoseResult:
    """单帧检测结果。"""

    present: bool  # 画面中是否检测到人
    landmarks: list[dict[str, float]]  # 33 个关键点，x/y/z 为归一化坐标，visibility 为可见度
    width: int  # 输入图像宽度（像素）
    height: int  # 输入图像高度（像素）


def decode_base64_image(data: str) -> np.ndarray:
    """把 base64 字符串（可带 data URL 前缀）解码为 OpenCV BGR 图像。

    参数:
        data: 前端上传的单帧图片 base64 文本。
    返回:
        shape 为 (H, W, 3)、dtype 为 uint8 的 BGR 图像数组。
    异常:
        ValueError: 文本为空、base64 非法或无法解码为图片时抛出。
    """
    if not isinstance(data, str) or not data.strip():
        raise ValueError("图片数据为空")
    payload = _DATA_URL_RE.sub("", data.strip())
    try:
        raw = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("图片不是合法的 base64 编码") from exc
    image = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("无法解码为图片，请上传 JPEG 或 PNG")
    return image


class PoseEngine:
    """PoseLandmarker 的线程安全封装（IMAGE 模式，逐帧独立推理）。"""

    def __init__(self, model_path: str | Path | None = None) -> None:
        """加载模型并创建 PoseLandmarker；模型文件缺失时抛出 FileNotFoundError。"""
        path = config.MODEL_PATH if model_path is None else model_path
        if not path.is_file():
            raise FileNotFoundError(
                f"未找到姿态模型文件：{path}。请先运行模型下载脚本获取 pose_landmarker_lite.task"
            )
        options = vision.PoseLandmarkerOptions(
            # Windows 上 MediaPipe 的 C++ 层打不开含中文的路径（例如本项目的“python大作业”目录），
            # 改为把模型读成字节传入 model_asset_buffer，路径里有没有中文都能加载。
            base_options=BaseOptions(model_asset_buffer=path.read_bytes()),
            running_mode=vision.RunningMode.IMAGE,
            num_poses=1,
            min_pose_detection_confidence=config.MIN_POSE_DETECTION_CONFIDENCE,
            min_pose_presence_confidence=config.MIN_POSE_PRESENCE_CONFIDENCE,
        )
        self._landmarker = vision.PoseLandmarker.create_from_options(options)
        self._lock = threading.Lock()

    def detect(self, bgr_image: np.ndarray) -> PoseResult:
        """对单帧 BGR 图像做人姿检测。

        参数:
            bgr_image: OpenCV 读取的 BGR 图像。
        返回:
            PoseResult；画面中无人时 present 为 False 且 landmarks 为空列表。
        """
        height, width = bgr_image.shape[:2]
        rgb = cv2.cvtColor(bgr_image, cv2.COLOR_BGR2RGB)
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        with self._lock:
            result = self._landmarker.detect(mp_image)
        if not result.pose_landmarks:
            return PoseResult(present=False, landmarks=[], width=width, height=height)
        landmarks = [
            {
                "x": float(lm.x),
                "y": float(lm.y),
                "z": float(lm.z),
                "visibility": float(lm.visibility),
            }
            for lm in result.pose_landmarks[0]
        ]
        return PoseResult(present=True, landmarks=landmarks, width=width, height=height)

    def close(self) -> None:
        """释放底层推理资源。"""
        self._landmarker.close()


_engine: PoseEngine | None = None
_engine_lock = threading.Lock()


def get_engine() -> PoseEngine:
    """返回进程内唯一的 PoseEngine 单例（首次调用时加载模型）。"""
    global _engine
    with _engine_lock:
        if _engine is None:
            _engine = PoseEngine()
        return _engine
