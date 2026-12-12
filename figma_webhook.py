"""Figma가 새 승인 버전을 알려 오면 감시기를 바로 깨운다.

알림을 받는 문은 검수 화면과 다른 포트에 따로 연다. 인터넷에 열리는 주소는 이 문 하나뿐이라
검수 화면과 검사 이력은 밖에서 보이지 않는다. 알림 내용은 깨우는 신호로만 쓰고
승인본은 언제나 Figma API에서 다시 읽는다.
"""

import hmac
import json
import re
import secrets
import shutil
import subprocess
import threading
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

api_url = "https://api.figma.com/v2/webhooks"
hook_path = "/figma-webhook"
max_body = 64 * 1024
tunnel_pattern = re.compile(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com")


class WebhookError(Exception):
    pass


class HookHandler(BaseHTTPRequestHandler):
    timeout = 10

    def do_POST(self):
        status = 404
        if self.path == hook_path:
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                length = -1
            status = 413 if length > max_body else 400
            if 0 < length <= max_body:
                status = self.server.hook.receive(self.rfile.read(length))
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):
        pass  # 밖에서 열린 주소라 아무 요청이나 들어온다. 받아들인 알림만 따로 적는다.


class FigmaWebhook:
    def __init__(self, watch, token, state_dir, port=8081, public_url=None, events=("FILE_VERSION_UPDATE",),
                 description="상점 썸네일 검수", name="figma-webhook", team_id=None):
        self.watch = watch
        # 팀 웹훅은 팀 안 모든 파일의 알림을 보낸다. 파일 웹훅 한도가 작은 요금제에서 쓴다.
        self.context = ("team", team_id) if team_id else ("file", watch.file_key)
        self.events = tuple(events)
        self.description = description
        self.token = token
        self.public_url = public_url
        self.passcode = secrets.token_urlsafe(32)
        self.state = Path(state_dir) / (name + ".json")
        self.webhook_ids = []
        self.tunnel = None
        self.closing = threading.Event()
        self.server = ThreadingHTTPServer(("127.0.0.1", port), HookHandler)
        self.server.hook = self

    def receive(self, body):
        """알림 하나를 확인하고 HTTP 상태를 돌려준다. 암호가 다르면 400으로 거절한다."""
        try:
            event = json.loads(body)
            passcode = str(event["passcode"]).encode()
        except (ValueError, KeyError, TypeError):
            return 400
        if not hmac.compare_digest(passcode, self.passcode.encode()):
            return 400
        if event.get("event_type") == "PING":
            self.watch.push_ready = True
            print("Figma 웹훅 연결 확인 · 이제 승인하면 바로 검사합니다.", flush=True)
        elif event.get("file_key") != self.watch.file_key:
            return 200
        elif event.get("event_type") == "FILE_VERSION_UPDATE" and self.accepts(str(event.get("label") or "")):
            self.watch.push_ready = True
            print(f"Figma 승인 알림 · {event['label']}", flush=True)
            self.watch.notify(str(event.get("version_id") or ""))
        elif event.get("event_type") == "FILE_COMMENT" and hasattr(self.watch, "on_comment"):
            self.watch.push_ready = True
            print("Figma 댓글 알림", flush=True)
            self.watch.on_comment(event)
        return 200

    def accepts(self, label):
        # 감시기가 이름 규칙을 따로 정하면 그것을 쓰고, 아니면 승인 머리말로 시작하는지만 본다.
        if hasattr(self.watch, "accepts"):
            return self.watch.accepts(label)
        return label.startswith(self.watch.prefix)

    def request(self, method, url, body=None):
        request = Request(url, method=method, data=json.dumps(body).encode() if body else None)
        request.add_unredirected_header("X-Figma-Token", self.token)
        request.add_header("Content-Type", "application/json")
        try:
            with urlopen(request, timeout=20) as response:
                return json.loads(response.read() or b"{}")
        except HTTPError as error:
            detail = error.read(300).decode("utf-8", "replace")
            hint = {403: "토큰에 webhooks:write 권한이 있는지, 파일 편집 권한이 있는지 확인하세요.",
                    404: "이미 없는 웹훅이거나 파일을 볼 수 없습니다."}.get(error.code, "")
            if "Upgrade to professional" in detail:
                hint, detail = "무료 팀의 파일이라 웹훅을 쓸 수 없습니다. Professional 이상 팀이어야 합니다.", ""
            raise WebhookError(f"Figma 웹훅 요청 실패 (HTTP {error.code}) {hint} {detail}".strip()) from error
        except (OSError, URLError, HTTPException, ValueError) as error:
            raise WebhookError("Figma 웹훅 주소에 연결할 수 없습니다.") from error

    def remove(self, webhook_id):
        self.request("DELETE", f"{api_url}/{webhook_id}")

    def saved_ids(self):
        saved = json.loads(self.state.read_text(encoding="utf-8"))
        return saved.get("ids") or [saved["id"]]

    def open_tunnel(self, attempts=8, pause=10):
        """이 PC의 알림 문에 임시 인터넷 주소를 붙인다. 무료 주소는 가끔 거절당해 다시 요청한다."""
        program = shutil.which("cloudflared")
        if not program:
            raise WebhookError("cloudflared가 없습니다. winget install Cloudflare.cloudflared 로 설치하세요.")
        for attempt in range(attempts):
            if attempt and self.closing.wait(pause):
                break
            url = self.try_tunnel(program)
            if url:
                self.closing.wait(8)  # 새 주소가 퍼지기 전에 등록하면 첫 연결 신호를 놓친다.
                return url
            self.stop_tunnel()
        raise WebhookError("임시 인터넷 주소를 만들지 못했습니다.")

    def try_tunnel(self, program):
        tunnel = self.tunnel = subprocess.Popen(
            [program, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{self.server.server_port}"],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
        found, settled = [], threading.Event()

        def read():
            # 끝까지 읽지 않으면 출력이 차서 cloudflared가 멈춘다.
            for line in tunnel.stderr:
                match = tunnel_pattern.search(line)
                if match and not found:
                    found.append(match[0])
                if "Registered tunnel connection" in line:
                    settled.set()
            settled.set()
            if self.watch.push_ready and not self.closing.is_set():
                self.watch.push_ready = False
                print(f"임시 인터넷 주소가 끊겼습니다. {self.watch.poll_note}", flush=True)

        threading.Thread(target=read, daemon=True).start()
        ready = settled.wait(40) and found and tunnel.poll() is None
        return found[0] if ready else None

    def register(self, url):
        for event_type in self.events:
            created = self.request("POST", api_url, {
                "event_type": event_type, "context": self.context[0], "context_id": self.context[1],
                "endpoint": url.rstrip("/") + hook_path, "passcode": self.passcode,
                "description": self.description,
            })
            self.webhook_ids.append(str(created["id"]))
            self.state.write_text(json.dumps({"ids": self.webhook_ids}), encoding="utf-8")
            print(f"Figma {self.context[0]} 웹훅 등록 · {event_type}", flush=True)

    def start(self, fallback_team=None):
        """문을 열고 Figma에 등록한다. 실패하면 이유를 적고 주기 조회만 쓴다."""
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        try:
            if self.state.exists():
                # 지난번에 창을 그냥 닫아 남은 웹훅이다. 파일마다 세 개까지만 둘 수 있어 먼저 지운다.
                try:
                    for old in self.saved_ids():
                        self.remove(old)
                except (WebhookError, ValueError, KeyError) as error:
                    print(f"지난 웹훅 정리 실패 · {error}", flush=True)
                self.state.unlink(missing_ok=True)
            url = self.public_url or self.open_tunnel()
            try:
                self.register(url)
            except WebhookError as error:
                if not fallback_team or "limit" not in str(error).lower():
                    raise
                print(f"파일 웹훅 한도 · {error}", flush=True)
                for webhook_id in self.webhook_ids.copy():
                    self.remove(webhook_id)
                    self.webhook_ids.remove(webhook_id)
                self.state.unlink(missing_ok=True)
                self.context = ("team", fallback_team)
                self.register(url)
            print("Figma 웹훅 등록 완료 · 첫 연결 신호를 기다립니다.", flush=True)
            return True
        except (WebhookError, KeyError, OSError) as error:
            print(f"웹훅 없이 계속합니다. {self.watch.poll_note} · {error}", flush=True)
            self.stop_tunnel()
            return False

    def stop_tunnel(self):
        if self.tunnel and self.tunnel.poll() is None:
            self.tunnel.terminate()

    def close(self):
        self.closing.set()
        try:
            for webhook_id in self.webhook_ids:
                self.remove(webhook_id)
            self.state.unlink(missing_ok=True)
        except WebhookError as error:
            print(f"웹훅 정리 실패 · 다음 실행 때 다시 지웁니다. {error}", flush=True)
        self.stop_tunnel()
        self.server.shutdown()
        self.server.server_close()
