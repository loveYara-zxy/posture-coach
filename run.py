"""项目入口：python run.py 启动后访问 http://127.0.0.1:5000。"""

from __future__ import annotations

from app import config, create_app

app = create_app()

if __name__ == "__main__":
    app.run(host=config.HOST, port=config.PORT, threaded=True, debug=False)
