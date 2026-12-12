"""Run the team review service behind an HTTPS reverse proxy on a Linux host."""

import argparse
import base64
import binascii
import hmac
import json
import os
import signal
import sqlite3
import subprocess
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from tracky.deployed_exports import InspectionFailed, InvalidExport, OldExport, RemoteExports
from tracky.figma_client import FigmaClient, FigmaError
from tracky.figma_watch import ApprovalWatch, connection, get_value
from review_server import ReviewHandler, resume_report
from tracky_status import record_issue
from tracky.slack_publisher import SlackClient, SlackPublisher
from tracky.tracky_env import load_env, root
from tracky_evidence import EvidenceTable
from unity_transfer import max_payload


class Deployment:
    def __init__(self, directory, env):
        config = json.loads((directory / "tracky.json").read_text())
        if len(config["tables"]) != 1:
            raise ValueError("expected one original Slack receipt")
        settings = config["tables"][0]
        self.table = EvidenceTable(settings, directory, config["team"])
        for db in (self.table.database, self.table.report_db):
            if db.parent != directory:
                raise ValueError("receipt must be inside the persistent directory")
        self.lock = threading.RLock()
        self.origin = env.get("TRACKY_PUBLIC_URL", "").rstrip("/")
        self.passwords = {role: env.get(key, "") for role, key in
                          (("viewer", "TRACKY_VIEW_PASSWORD"), ("operator", "TRACKY_OPERATOR_PASSWORD"),
                           ("upload", "TRACKY_UPLOAD_TOKEN"))}
        if len(set(self.passwords.values())) != 3 or any(len(v) < 20 for v in self.passwords.values()):
            raise ValueError("configure three distinct access credentials of at least 20 characters")
        mode = env.get("TRACKY_PUBLISH", "false").lower()
        if mode not in ("true", "false"):
            raise ValueError("invalid TRACKY_PUBLISH")
        self.active = mode == "true"
        self.online = bool(env.get("FIGMA_TOKEN"))
        self.publisher = None
        samples = directory / "samples"
        change = json.loads((samples / "change.json").read_text())
        item = change["item"]["id"]
        if (item, change["release_id"]) != (settings["item"], settings["release"]):
            raise ValueError("snapshot release or item mismatch")
        client = FigmaClient(settings["file"], env.get("FIGMA_TOKEN", ""))
        self.watch = ApprovalWatch(client, settings["file"], change, directory, samples,
                                   prefix=f"검수 승인/{settings['release']}/{item}/", card_name=f"item:{item}",
                                   layer_name="thumbnail", channel_id=settings["channel"], database=self.table.report_db)
        self.watch.list_pages = False
        self.watch.poll_note = "Unity 내보내기를 기다리는 중"
        resume_report(self.watch, settings["message_ts"])
        self.exports = RemoteExports(directory, self.watch)
        if self.active:
            if not self.online or not env.get("SLACK_BOT_TOKEN") or not env.get("SLACK_APP_TOKEN"):
                raise ValueError("configure Figma, Slack bot and Socket Mode credentials")
            if (directory / ".rehearsal").exists():
                raise ValueError("use the final snapshot taken after stopping the old writers")
            original = urlsplit(self.origin)
            if original.scheme != "https" or not original.hostname or original.path or original.query or original.fragment or original.username:
                raise ValueError("set the public HTTPS origin before activation")
            slack = SlackClient(env["SLACK_BOT_TOKEN"])
            identity = slack.call("auth.test", {}, write=True)
            if identity.get("team_id") != config["team"] or not identity.get("bot_id"):
                raise ValueError("unexpected Slack bot workspace")
            messages = slack.call("conversations.history", dict(channel=settings["channel"], oldest=self.table.ts,
                                   latest=self.table.ts, inclusive="true", limit=1))["messages"]
            with connection(self.table.database) as db:
                marker = get_value(db, "claim")["marker"]
            msg = next((m for m in messages if m["ts"] == self.table.ts), {})
            block_id = next(iter(msg.get("blocks", [])), {}).get("block_id", "")
            if msg.get("user") != identity["user_id"] or not (block_id == marker or block_id.startswith(marker + "-")):
                raise ValueError("could not verify original Slack message and bot")
            self.publisher = SlackPublisher(self.watch, slack, quiet_repeats=True)
        else:
            (directory / ".rehearsal").touch()

    def poll(self, stop):
        while not stop.is_set():
            delay = 60
            try:
                with self.lock:
                    received = self.exports.apply()
                    if received and self.online:
                        self.watch.poll_note = "Figma 승인 버전을 확인 중"
                        self.watch.poll()
                    elif self.online:
                        self.watch.client.revision()
                    record_issue(self.watch.database, "Figma 조회")
            except InspectionFailed:
                print("Unity 이미지 검수 재시도", flush=True)
            except (FigmaError, OSError, ValueError, KeyError, sqlite3.Error, RuntimeError) as error:
                record_issue(self.watch.database, "Figma 조회", str(error))
                print("Approval or export retry:", type(error).__name__, flush=True)
                delay = max(delay, getattr(error, "retry_after", 0))
            stop.wait(delay)


class TeamHandler(ReviewHandler):
    server_version = "Tracky"

    def setup(self):
        super().setup()
        self.connection.settimeout(20)

    def log_request(self, code="-", size="-"):
        # Paths, headers and request bodies are deliberately excluded.
        pass

    def role(self):
        value = self.headers.get("Authorization", "")
        if value.startswith("Basic "):
            try:
                name, separator, password = base64.b64decode(value[6:], validate=True).decode().partition(":")
            except (UnicodeError, binascii.Error):
                return None
            if separator and name in ("viewer", "operator") and hmac.compare_digest(
                    password.encode(), self.server.app.passwords[name].encode()):
                return name
        return None

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/healthz":
            self.send_content(b"ok", "text/plain")
            return
        if not path.startswith("/mock/"):
            self.send_error(404)
            return
        role = self.role()
        if not role:
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="Tracky", charset="UTF-8"')
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        app = self.server.app
        relative = unquote(path).removeprefix("/mock/")
        mime = {".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
        # Older image links still resolve after Unity switches the live sample directory.
        with app.lock:
            for directory in (self.watch.mock_dir, app.exports.original):
                asset = (directory / relative).resolve()
                if asset.is_relative_to(directory) and asset.suffix.lower() in mime and asset.is_file():
                    self.send_content(asset.read_bytes(), mime[asset.suffix.lower()])
                    return
        self.send_error(404)

    def do_POST(self):
        path = urlsplit(self.path).path
        app = self.server.app
        if path != "/unity/export":
            self.send_error(404)
            return
        expected = "Bearer " + app.passwords["upload"]
        if not hmac.compare_digest(self.headers.get("Authorization", "").encode(), expected.encode()):
            self.send_error(403)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            size = 0
        if self.headers.get_content_type() != "application/json" or not 0 < size <= max_payload:
            record_issue(app.watch.database, "Unity 수신", "요청 형식 또는 파일 크기가 유효하지 않습니다")
            self.send_error(413)
            return
        try:
            payload = self.rfile.read(size)
            if len(payload) != size:
                raise InvalidExport("전송이 끝나기 전에 연결이 닫혔습니다")
            with app.lock:
                app.exports.accept(payload)
                record_issue(app.watch.database, "Unity 수신")
        except OldExport:
            record_issue(app.watch.database, "Unity 수신", "기존 저장본보다 오래되었거나 동일 시각에 내용이 다른 전송입니다")
            self.send_error(409)
            return
        except InvalidExport as exc:
            record_issue(app.watch.database, "Unity 수신", str(exc))
            self.send_error(422)
            return
        except (OSError, sqlite3.Error) as exc:
            record_issue(app.watch.database, "Unity 수신", str(exc))
            self.send_error(503)
            return
        except InspectionFailed:
            self.send_error(503)
            return
        self.send_content(b"accepted", "text/plain")


def main():
    import fcntl  # Single-writer lock on the production Linux volume.

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    load_env()
    directory = Path(os.environ.get("TRACKY_DATA_DIR", ".tracky-data")).resolve()
    os.umask(0o077)
    with (directory / ".writer.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        app = Deployment(directory, os.environ)
        with ThreadingHTTPServer(("127.0.0.1", args.port), TeamHandler) as http:
            http.app, http.watch = app, app.watch
            stop = threading.Event()
            signal.signal(signal.SIGTERM, lambda *_: stop.set())
            signal.signal(signal.SIGINT, lambda *_: stop.set())
            http.timeout = 0.5
            workers = [threading.Thread(target=app.poll, args=(stop,), daemon=True)]
            child = None
            if app.publisher:
                workers.append(threading.Thread(target=app.publisher.run, args=(stop,), daemon=True))
                child = subprocess.Popen([sys.executable, root / "tracky_evidence.py", directory / "tracky.json", "--apply"])
            try:
                for worker in workers:
                    worker.start()
                print("Tracky ready", f"port={http.server_port}", f"publishing={app.active}", flush=True)
                while not stop.is_set():
                    if (child and child.poll() is not None) or not all(w.is_alive() for w in workers):
                        raise RuntimeError("worker exited")
                    http.handle_request()
            finally:
                stop.set()
                if child and child.poll() is None:
                    child.terminate()
                    child.wait(timeout=15)


if __name__ == "__main__":
    main()
