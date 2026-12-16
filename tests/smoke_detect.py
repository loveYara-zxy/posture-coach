"""冒烟测试：/api/detect 的关键点返回与错误处理。

用法（项目根目录）：
    python tests/smoke_detect.py                  # 只测异常分支与无人画面
    python tests/smoke_detect.py 有人照片.jpg     # 额外验证"检测到 33 个关键点"
"""

from __future__ import annotations

import base64
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2
import numpy as np

from app import create_app


def _b64_jpeg(image: np.ndarray) -> str:
    """把 BGR 图像编码成 JPEG 再转 base64（与前端上传格式一致）。"""
    ok, buf = cv2.imencode(".jpg", image)
    assert ok
    return "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode("ascii")


def main() -> int:
    """运行冒烟测试，全部通过返回 0。"""
    client = create_app().test_client()

    # 1. 健康检查
    r = client.get("/api/health")
    assert r.status_code == 200 and r.get_json()["model_ready"] is True, r.get_json()

    # 2. 缺少 image 字段 → 400
    r = client.post("/api/detect", json={})
    assert r.status_code == 400 and r.get_json()["ok"] is False, r.get_json()

    # 3. 非法 base64 → 400
    r = client.post("/api/detect", json={"image": "这不是base64!!"})
    assert r.status_code == 400 and r.get_json()["ok"] is False, r.get_json()

    # 4. 纯色图片里没有人 → 200 且 present=false
    blank = np.full((480, 640, 3), 128, dtype=np.uint8)
    r = client.post("/api/detect", json={"image": _b64_jpeg(blank)})
    body = r.get_json()
    assert r.status_code == 200 and body["ok"] is True and body["present"] is False, body
    assert body["landmarks"] == [], body

    # 5. 可选：有人照片 → present=true 且 33 个关键点
    if len(sys.argv) > 1:
        img = cv2.imread(sys.argv[1])
        assert img is not None, f"读不到图片：{sys.argv[1]}"
        r = client.post("/api/detect", json={"image": _b64_jpeg(img)})
        body = r.get_json()
        assert body["present"] is True, body
        assert len(body["landmarks"]) == 33, len(body["landmarks"])
        assert set(body["landmarks"][0]) == {"x", "y", "z", "visibility"}
        print(f"有人照片：present={body['present']}，关键点数={len(body['landmarks'])}")
    else:
        print("（未传人像照片，跳过第 5 项）")

    print("冒烟测试全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
