"""저장소 루트에서 python review_server.py 실행 후 /review를 연다."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from review_ui import render_review
from thumbnail_compare import compare_thumbnail


root_dir = Path(__file__).resolve().parent
mock_dir = root_dir / "mock"
required_slots = ("shop-list", "shop-detail")


def read_sample(name):
    return json.loads((mock_dir / name).read_text(encoding="utf-8"))


def inspect_release():
    change = read_sample("change.json")
    locations = read_sample("surfaces.json")
    catalog = read_sample("shop-catalog.json")
    if not change["release_id"] == locations["release_id"] == catalog["release_id"]:
        raise ValueError("세 샘플의 배포 ID가 서로 다릅니다.")
    if "thumbnail" not in change["changed_fields"]:
        raise ValueError("이 배포의 변경 필드에 썸네일이 없습니다.")

    surfaces = {surface["slot"]: surface for surface in locations["surfaces"]}
    if len(locations["surfaces"]) != len(required_slots) or surfaces.keys() != set(required_slots):
        raise ValueError("필수 검사 위치 두 곳을 식별할 수 없습니다.")
    targets = [item for item in catalog["items"] if item["under_review"]]
    if len(targets) != 1 or targets[0]["id"] != change["item"]["id"]:
        raise ValueError("카탈로그의 검수 대상과 배포 아이템이 일치하지 않습니다.")
    if targets[0]["thumbnail"] != surfaces["shop-list"]["observed_path"]:
        raise ValueError("카탈로그와 목록 검사 위치가 서로 다른 썸네일을 가리킵니다.")

    results = [
        compare_thumbnail(
            slot, change["previous_path"], change["approved_path"], surfaces[slot]["observed_path"]
        )
        for slot in required_slots
    ]
    return render_review(change, catalog, surfaces, results)


class ReviewHandler(BaseHTTPRequestHandler):
    def send_content(self, content, content_type, status=200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        path = unquote(urlsplit(self.path).path)
        if path == "/review":
            try:
                page = inspect_release()
            except (KeyError, ValueError, OSError) as error:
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
