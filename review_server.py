"""저장소 루트에서 python review_server.py 실행 후 /review를 연다."""

import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from review_ui import render_review
from review_history import record_inspection
from review_inspection import inspect_release, mock_dir


root_dir = Path(__file__).resolve().parent
history_path = root_dir / ".review-history.sqlite3"


class ReviewHandler(BaseHTTPRequestHandler):
    def send_content(self, content, content_type, status=200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        path = unquote(urlsplit(self.path).path)
        if path == "/review":
            try:
                inspection = inspect_release()
                history = record_inspection(inspection, history_path)
                page = render_review(inspection, history)
            except (KeyError, ValueError, OSError, sqlite3.Error) as error:
                message = f"검수 데이터를 불러올 수 없습니다. {error}"
                self.send_content(message.encode("utf-8"), "text/plain; charset=utf-8", 500)
                return
            self.send_content(page.encode("utf-8"), "text/html; charset=utf-8")
            return

        if path == "/review.css":
            asset = root_dir / "review.css"
            content_type = "text/css; charset=utf-8"
        elif path.startswith("/mock/") and path.endswith(".svg"):
            asset = (mock_dir / path.removeprefix("/mock/")).resolve()
            if not asset.is_relative_to(mock_dir):
                self.send_error(404)
                return
            content_type = "image/svg+xml"
        else:
            self.send_error(404)
            return
        try:
            content = asset.read_bytes()
        except OSError:
            self.send_error(404)
            return
        self.send_content(content, content_type)


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 8080), ReviewHandler) as server:
        print("http://127.0.0.1:8080/review", flush=True)
        server.serve_forever()
