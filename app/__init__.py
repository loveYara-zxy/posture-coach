"""Flask 应用工厂：注册接口蓝图、托管前端静态页面、统一错误返回。"""

from __future__ import annotations

from flask import Flask, jsonify, send_from_directory
from flask_cors import CORS

from . import config


def create_app() -> Flask:
    """创建并配置 Flask 应用实例。"""
    app = Flask(__name__, static_folder=str(config.WEB_DIR), static_url_path="")
    app.config["MAX_CONTENT_LENGTH"] = config.MAX_UPLOAD_BYTES
    app.json.ensure_ascii = False  # 中文错误信息原样输出
    CORS(app)

    from .routes import api_bp

    app.register_blueprint(api_bp)

    @app.get("/")
    def index():
        """返回成员 B 的单页面；页面尚未就绪时给出文字提示而不是 404。"""
        index_file = config.WEB_DIR / "index.html"
        if index_file.is_file():
            return send_from_directory(config.WEB_DIR, "index.html")
        html = (
            "<meta charset='utf-8'><p>前端页面（web/index.html）尚未就绪。"
            "第 1 轮联调可访问 <a href='/demo'>/demo</a>。</p>"
        )
        return html, 200

    @app.get("/demo")
    def detect_demo():
        """第 1 轮联调用的临时演示页（tests/detect_demo.html），正式页面由 web/ 提供。"""
        if config.DEMO_PAGE_PATH.is_file():
            return send_from_directory(config.DEMO_PAGE_PATH.parent, config.DEMO_PAGE_PATH.name)
        return jsonify({"ok": False, "error": "演示页不存在"}), 404

    @app.errorhandler(413)
    def too_large(_error):
        """请求体超过上限时返回 JSON，而不是 Flask 默认的 HTML 页面。"""
        return jsonify({"ok": False, "error": "图片过大，单帧不能超过 5 MB"}), 413

    return app
