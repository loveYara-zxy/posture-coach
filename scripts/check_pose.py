"""A3 最小验证脚本：用 PoseLandmarker 对一张图片做检测并打印关键点。

用法（在项目根目录、激活虚拟环境后）：
    python scripts/check_pose.py 某张人像图片.jpg
    python scripts/check_pose.py --camera            # 用摄像头抓一帧测试（需本机有摄像头）

验收标准：输出 "检测到人：True" 以及 33 个关键点；至少鼻、双耳、双肩、双髋可见。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# 允许直接 `python scripts/check_pose.py` 运行时找到 app 包
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2

from app.pose_engine import LANDMARK_NAMES, PoseEngine

KEY_POINTS = ["nose", "left_ear", "right_ear", "left_shoulder", "right_shoulder", "left_hip", "right_hip"]


def main() -> int:
    """读取图片或摄像头单帧，运行 PoseLandmarker 并打印关键点摘要。"""
    parser = argparse.ArgumentParser(description="PoseLandmarker 最小验证")
    parser.add_argument("image", nargs="?", help="测试图片路径")
    parser.add_argument("--camera", action="store_true", help="从默认摄像头抓取一帧")
    args = parser.parse_args()

    if args.camera:
        cap = cv2.VideoCapture(0)
        ok, bgr = cap.read()
        cap.release()
        if not ok:
            print("无法从摄像头读取画面")
            return 1
    elif args.image:
        path = Path(args.image)
        if not path.is_file():
            print(f"图片不存在：{path}")
            return 1
        bgr = cv2.imread(str(path))
    else:
        parser.print_help()
        return 1

    engine = PoseEngine()
    result = engine.detect(bgr)
    print(f"图像尺寸：{result.width}x{result.height}")
    print(f"检测到人：{result.present}")
    if not result.present:
        return 0
    print(f"关键点数量：{len(result.landmarks)}")
    for name in KEY_POINTS:
        idx = LANDMARK_NAMES.index(name)
        lm = result.landmarks[idx]
        print(f"  [{idx:2d}] {name:<14} x={lm['x']:.3f} y={lm['y']:.3f} z={lm['z']:+.3f} vis={lm['visibility']:.2f}")
    engine.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
