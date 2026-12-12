"""저장소 루트에서 python review_server.py 실행 후 /review를 연다."""

import argparse
import json
import os
import re
import shutil
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from tracky.figma_client import FigmaClient
from tracky.figma_watch import ApprovalWatch, connection, get_value
from tracky.figma_webhook import FigmaWebhook
from tracky.notice_watch import NoticeWatch
from tracky.review_ui import render_review, render_watch
from tracky.review_history import record_inspection
from tracky.review_inspection import inspect_release, mock_dir, read_sample
from tracky.slack_publisher import SlackClient, SlackPublisher
from unity_watch import UnityWatch, prepare_samples


root_dir = Path(__file__).resolve().parent
history_path = root_dir / ".review-history.sqlite3"


class ReviewHandler(BaseHTTPRequestHandler):
    @property
    def watch(self):
        return getattr(self.server, "watch", None)

    def send_content(self, content, content_type, status=200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        if content_type == "image/svg+xml":
            self.send_header("Content-Security-Policy", "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:")
        self.end_headers()
        self.wfile.write(content)

    def do_POST(self):
        if urlsplit(self.path).path != "/review" or self.watch is None:
            self.send_error(404)
            return
        try:
            self.watch.recheck()
        except (KeyError, ValueError, OSError, sqlite3.Error) as error:
            self.send_content(str(error).encode(), "text/plain; charset=utf-8", 500)
            return
        self.send_response(303)
        self.send_header("Location", "/review")
        self.end_headers()

    def do_GET(self):
        path = unquote(urlsplit(self.path).path)
        publisher = getattr(self.server, "publisher", None)
        if path == "/integration/slack" and publisher:
            content = json.dumps(publisher.status(), ensure_ascii=False)
            self.send_content(content.encode(), "application/json; charset=utf-8")
            return
        if path == "/integration/results" and self.watch:
            try:
                after = int(parse_qs(urlsplit(self.path).query).get("after", ["0"])[0])
            except ValueError:
                self.send_error(400)
                return
            content = json.dumps(self.watch.results_after(after), ensure_ascii=False)
            self.send_content(content.encode(), "application/json; charset=utf-8")
            return
        if path == "/review":
            try:
                if self.watch:
                    page = render_watch(self.watch, publisher.status() if publisher else None)
                else:
                    inspection = inspect_release()
                    history = record_inspection(inspection, history_path, include_evidence=True)
                    page = render_review(inspection, history)
            except (KeyError, ValueError, OSError, sqlite3.Error) as error:
                message = f"검수 데이터를 불러올 수 없습니다. {error}"
                self.send_content(message.encode("utf-8"), "text/plain; charset=utf-8", 500)
                return
            self.send_content(page.encode("utf-8"), "text/html; charset=utf-8")
            return

        if path == "/review.css":
            asset = root_dir / "tracky" / "review.css"
            content_type = "text/css; charset=utf-8"
        elif path.startswith("/mock/") and Path(path).suffix.lower() in {".svg", ".png", ".jpg", ".jpeg"}:
            directory = self.watch.mock_dir if self.watch else mock_dir
            asset = (directory / path.removeprefix("/mock/")).resolve()
            if not asset.is_relative_to(directory):
                self.send_error(404)
                return
            content_type = {".svg": "image/svg+xml", ".png": "image/png",
                            ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}[asset.suffix.lower()]
        else:
            self.send_error(404)
            return
        try:
            content = asset.read_bytes()
        except OSError:
            self.send_error(404)
            return
        self.send_content(content, content_type)


def resume_report(watch, message_ts):
    """지정한 기존 게시 영수증과 마지막 검사 대상이 같을 때만 이어 쓴다."""
    receipt = watch.database.with_suffix(f".{watch.channel_id}.slack.sqlite3")
    if receipt.is_file():
        with connection(receipt) as db:
            ts, sequence = get_value(db, "ts"), get_value(db, "sequence")
        if ts == message_ts and sequence:
            reports = watch.results_after(sequence - 1)
            if reports and reports[0]["sequence"] == sequence and reports[0]["channel_id"] == watch.channel_id:
                return
    raise ValueError("이 입력·채널에 지정한 기존 검수표의 게시 영수증이 없습니다.")


def main():
    parser = argparse.ArgumentParser(description="상점 검수 화면과 선택적 Figma 자동 감시")
    parser.add_argument("--figma-file", help="감시할 Figma 디자인 파일 키")
    parser.add_argument("--approval-prefix", default="검수 승인/{release_id}/{item_id}/",
                        help="승인 이름 접두사. 이어지는 문자열은 페이지 이름")
    parser.add_argument("--card-name", default="item:{item_id}", help="대상 상품 카드 레이어 이름")
    parser.add_argument("--thumbnail-name", default="thumbnail")
    parser.add_argument("--approver-id", help="허용할 Figma 사용자 ID (생략 시 이름 규칙만 검사)")
    parser.add_argument("--slack-channel", help="결과를 받을 개발팀 채널 ID")
    parser.add_argument("--post-to-slack", action="store_true",
                        help="지정한 채널에 최초 검수표를 게시하고 재검사로 갱신")
    parser.add_argument("--state-dir", type=Path, default=root_dir / ".integration",
                        help="기존 승인·검사·Slack 게시 DB가 있는 디렉터리")
    parser.add_argument("--resume-message", help="기존 샘플 검수표 메시지 ID를 확인하고 같은 표를 계속 갱신")
    parser.add_argument("--samples", type=Path, default=mock_dir,
                        help="Figma 모드에서 사용할 샘플 JSON과 관측 SVG 폴더")
    parser.add_argument("--interval", type=int, default=60, help="자동 조회 간격(초)")
    parser.add_argument("--figma-webhook", action="store_true",
                        help="승인 즉시 검사하도록 Figma 웹훅을 등록. 끝낼 때 지운다")
    parser.add_argument("--webhook-url", help="알림을 받을 공개 주소 (생략 시 cloudflared로 임시 주소 생성)")
    parser.add_argument("--webhook-port", type=int, default=8081)
    parser.add_argument("--no-page-list", action="store_true",
                        help="승인 대기 페이지 표시를 끄기. 파일을 고칠 때마다 쓰이는 월 한도 조회를 아낀다")
    parser.add_argument("--unity-project", type=Path,
                        help="상점 그림을 내보내는 Unity 프로젝트 폴더. 지정하면 관측 그림을 여기서 읽기")
    parser.add_argument("--watch-notices", action="store_true",
                        help="공식 사이트의 실제 공지를 감시해 달라진 것을 검수표 아래에 싣기")
    parser.add_argument("--notice-interval", type=int, default=600, help="공지 조회 간격(초)")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    watch = None
    publisher = None
    webhook = None
    if args.post_to_slack and not (args.figma_file and args.slack_channel and os.getenv("SLACK_BOT_TOKEN")):
        parser.error("--post-to-slack에는 --figma-file, --slack-channel과 SLACK_BOT_TOKEN이 필요합니다.")
    if args.resume_message and not args.post_to_slack:
        parser.error("--resume-message에는 --post-to-slack과 기존 게시 채널이 필요합니다.")
    if args.watch_notices and (not args.figma_file or args.notice_interval < 60):
        parser.error("--watch-notices에는 --figma-file과 60초 이상의 조회 간격이 필요합니다.")
    if args.figma_webhook and not args.figma_file:
        parser.error("--figma-webhook에는 --figma-file이 필요합니다.")
    if args.unity_project and not (args.figma_file and args.unity_project.is_dir()):
        parser.error("--unity-project에는 --figma-file과 실제로 있는 프로젝트 폴더가 필요합니다.")
    if args.figma_file:
        token = os.getenv("FIGMA_TOKEN")
        if not token or args.interval < 1:
            parser.error("FIGMA_TOKEN과 양수인 조회 간격이 필요합니다.")
        if args.slack_channel and not re.fullmatch(r"[CG][A-Z0-9]+", args.slack_channel):
            parser.error("--slack-channel에는 채널 ID 하나를 지정하세요.")
        directory = args.samples.resolve()
        if args.unity_project and not args.resume_message:
            directory = prepare_samples(directory, args.state_dir / "unity").resolve()
        change = read_sample("change.json", directory)
        fields = {"release_id": change["release_id"], "item_id": change["item"]["id"]}
        try:
            prefix = args.approval_prefix.format(**fields)
            card_name = args.card_name.format(**fields)
        except (ValueError, KeyError, IndexError) as error:
            parser.error(f"승인 이름 또는 카드 이름 규칙을 확인하세요. {error}")
        if not prefix.strip() or not card_name.strip() or not args.thumbnail_name.strip():
            parser.error("승인 접두사, 상품 카드와 썸네일 이름은 필수입니다.")
        client = FigmaClient(args.figma_file, token)
        watch = ApprovalWatch(client, args.figma_file, change, args.state_dir, directory,
                              prefix=prefix, card_name=card_name, layer_name=args.thumbnail_name,
                              approver_id=args.approver_id, channel_id=args.slack_channel)
        if args.resume_message:
            try:
                resume_report(watch, args.resume_message)
            except ValueError as error:
                parser.error(str(error))
            if args.unity_project:
                directory = prepare_samples(directory, args.state_dir / ("unity-" + watch.database.stem)).resolve()
                cache = watch.mock_dir / "approved-cache"
                if cache.is_dir():
                    shutil.copytree(cache, directory / "approved-cache", dirs_exist_ok=True)
                watch.mock_dir = directory
        watch.list_pages = not args.no_page_list
        if args.unity_project:
            watch.unity_watch = UnityWatch(args.unity_project, directory, change["item"]["id"],
                                           on_change=watch.observation_changed)
        if args.watch_notices:
            # 공지가 달라지면 재검사해 같은 Slack 메시지를 갱신한다. 게시한 표가 없으면 아무 일도 없다.
            watch.notice_watch = NoticeWatch(args.state_dir, on_change=watch.recheck)
        if args.post_to_slack:
            publisher = SlackPublisher(watch, SlackClient(os.environ["SLACK_BOT_TOKEN"]))
        print(f"승인 이름: {prefix}<페이지 이름> | 카드: {card_name}", flush=True)
    with ThreadingHTTPServer(("127.0.0.1", args.port), ReviewHandler) as server:
        server.watch = watch
        server.publisher = publisher
        stop = threading.Event()
        if watch:
            worker = threading.Thread(target=watch.run, args=(stop, args.interval), daemon=True)
            worker.start()
        if watch and watch.unity_watch:
            threading.Thread(target=watch.unity_watch.run, args=(stop,), daemon=True).start()
        if watch and watch.notice_watch:
            threading.Thread(target=watch.notice_watch.run, args=(stop, args.notice_interval),
                             daemon=True).start()
        if args.figma_webhook:
            watch.poll_note = f"Figma를 {args.interval}초마다 확인합니다."
            webhook = FigmaWebhook(watch, token, args.state_dir,
                                   port=args.webhook_port, public_url=args.webhook_url)
            threading.Thread(target=webhook.start, daemon=True).start()
        if publisher:
            threading.Thread(target=publisher.run, args=(stop,), daemon=True).start()
        print(f"http://127.0.0.1:{server.server_port}/review", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()
            if webhook:
                webhook.close()


if __name__ == "__main__":
    main()
