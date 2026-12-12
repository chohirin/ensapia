"""승인 대기, 승인 기준, 위치별 검사와 Slack 인계 데이터를 로컬에 보존한다."""

import hashlib
import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote, urlencode

from tracky.figma_client import FigmaError, TargetError
from tracky.review_inspection import Inspection, inspect_release
from tracky.review_ui import status_labels


# Figma는 파일 내용 조회를 달마다 제한하고 며칠 뒤에 오라고도 한다. 그동안 승인 이력은 계속 본다.
longest_pause = 600


@contextmanager
def connection(path, write=False):
    db = sqlite3.connect(path, timeout=15)
    db.row_factory = sqlite3.Row
    try:
        if write:
            db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    finally:
        db.close()


def get_value(db, key):
    row = db.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else None


def set_value(db, key, value):
    db.execute("INSERT OR REPLACE INTO state VALUES (?, ?)", (key, json.dumps(value)))


class ApprovalWatch:
    def __init__(self, client, file_key, change, state_dir, mock_dir, *,
                 prefix, card_name, layer_name, approver_id=None, channel_id=None, database=None):
        self.client = client
        self.file_key = file_key
        self.change = change
        self.prefix = prefix
        self.card_name = card_name
        self.layer_name = layer_name
        self.approver_id = approver_id
        self.channel_id = channel_id
        self.mock_dir = mock_dir.resolve()
        self.kept_dir = state_dir / "approved-versions"
        self.list_pages = True  # 끄면 승인 대기 페이지 표시를 포기하고 파일 내용 조회를 아낀다
        self._pages_after = 0  # 이 시각 전에는 페이지 목록을 다시 묻지 않는다
        self.push_ready = False  # 웹훅으로 신호를 한 번이라도 받았는지
        self.poll_note = "Figma를 주기적으로 확인합니다."
        self._wake = threading.Event()
        self._awaited = None
        self.unity_watch = None  # Unity 내보내기 감시. 켜면 관측 그림이 Unity에서 온다.
        self.deployment_floor = None  # 운영 감시 도입 직전의 마지막 검사 순번
        self.notice_watch = None  # 실제 공지 감시. 켜지 않으면 인계에 싣지 않는다.
        identity = [file_key, change["release_id"], change["item"]["id"], prefix,
                    card_name, layer_name, approver_id, str(mock_dir.resolve())]
        key = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
        state_dir.mkdir(parents=True, exist_ok=True)
        self.database = database if database is not None else state_dir / (key + ".sqlite3")
        with connection(self.database) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS pages (id TEXT PRIMARY KEY, name TEXT, status TEXT);
                CREATE TABLE IF NOT EXISTS approvals (id TEXT PRIMARY KEY, snapshot TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS reports (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, version TEXT NOT NULL,
                    inspection TEXT NOT NULL, handoff TEXT NOT NULL
                );
            """)

    def save_asset(self, content):
        directory = self.mock_dir / "approved-cache"
        directory.mkdir(exist_ok=True)
        path = directory / (hashlib.sha256(content).hexdigest() + ".svg")
        if not path.exists():
            with NamedTemporaryFile(dir=directory, delete=False) as temp:
                temp.write(content)
            try:
                # 이름이 내용 해시라 먼저 온 쪽과 내용이 같다. Windows에서 덮어쓰면 읽던 쪽이 실패한다.
                Path(temp.name).rename(path)
            except FileExistsError:
                Path(temp.name).unlink()
        return str(path.relative_to(self.mock_dir))

    def kept_path(self, version):
        """승인 버전은 한 번 정해지면 바뀌지 않는다. 받은 그림을 파일, 이름, 시각으로 묶어 남긴다."""
        key = json.dumps([self.file_key, version["label"], version["created_at"],
                          self.card_name, self.layer_name], ensure_ascii=False)
        return self.kept_dir / (hashlib.sha256(key.encode()).hexdigest() + ".json")

    def thumbnail(self, version, page_name):
        kept = self.kept_path(version)
        if kept.exists():
            saved = json.loads(kept.read_text(encoding="utf-8"))
            print(f"받아 둔 승인본 사용 · {version['label']}", flush=True)
            return saved["page_id"], saved["node_id"], saved["svg"].encode()
        page_id, node_id, content = self.client.thumbnail(
            version["id"], page_name, self.card_name, self.layer_name)
        self.keep(version, page_id, node_id, content)
        return page_id, node_id, content

    def keep(self, version, page_id, node_id, content):
        self.kept_dir.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile("w", encoding="utf-8", newline="", dir=self.kept_dir, delete=False) as temp:
            json.dump(dict(label=version["label"], created_at=version["created_at"], page_id=page_id,
                           node_id=node_id, svg=content.decode("utf-8")), temp, ensure_ascii=False)
        try:
            Path(temp.name).rename(self.kept_path(version))
        except FileExistsError:
            Path(temp.name).unlink()

    def snapshot(self, version):
        page_name = version["label"][len(self.prefix):].strip()
        snapshot = {k: version[k] for k in ("id", "created_at", "label", "user")}
        snapshot.update(page=page_name, description=version.get("description") or "")
        query = {"version-id": version["id"]}
        try:
            page_id, node_id, content = self.thumbnail(version, page_name)
            snapshot.update(page_id=page_id, node_id=node_id, path=self.save_asset(content))
            query["node-id"] = node_id
        except TargetError as error:
            snapshot.update(path="approved-cache/unavailable.svg", input_error=str(error))
        snapshot["url"] = ("https://www.figma.com/design/" + quote(self.file_key, safe="")
                           + "/?" + urlencode(query))
        return snapshot

    def discover(self, revision, baseline):
        if time.monotonic() < self._pages_after:
            return
        try:
            pages = self.client.pages()
        except FigmaError as error:
            if not error.retry_after:
                raise
            # 페이지 목록은 승인 대기 표시에만 쓴다. 조회 한도에 걸려도 승인본 검사는 이어간다.
            self._pages_after = time.monotonic() + error.retry_after
            print(f"페이지 목록은 나중에 확인합니다 · {error}", flush=True)
            return
        with connection(self.database, write=True) as db:
            for page_id, name in pages.items():
                db.execute("""
                    INSERT INTO pages VALUES (?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET name=excluded.name
                """, (page_id, name, "기존 페이지" if baseline else "승인 대기"))
            for row in db.execute("SELECT id FROM pages").fetchall():
                if row["id"] not in pages:
                    db.execute("DELETE FROM pages WHERE id=?", (row["id"],))
            set_value(db, "revision", revision)

    def poll(self):
        with connection(self.database) as db:
            deployed = self.deployment_floor is not None
            initialized = "deployment_initialized" if deployed else "initialized"
            baseline_key = "deployment_baseline_versions" if deployed else "baseline_versions"
            baseline = not get_value(db, initialized)
            baseline_versions = get_value(db, baseline_key) if baseline else None
            cursor = get_value(db, "cursor")
            old_revision = get_value(db, "revision")
        if baseline and baseline_versions is None:
            baseline_versions = self.client.approvals(self.prefix, self.approver_id, baseline=True)
            # 첫 승인본의 다운로드가 실패해도 재시도 중 생긴 승인을 건너뛰지 않는다.
            with connection(self.database, write=True) as db:
                if get_value(db, baseline_key) is not None:
                    return
                set_value(db, baseline_key, baseline_versions)
            if baseline_versions:
                print(f"Figma 승인 이력 확인 · {baseline_versions[0]['label']}", flush=True)
        if self.list_pages:
            revision = self.client.revision()
            if revision != old_revision:
                self.discover(revision, old_revision is None)
        # 페이지 발견은 승인 목록 요청이나 승인 이미지 다운로드를 기다리지 않는다.
        versions = baseline_versions if baseline else self.client.approvals(
            self.prefix, self.approver_id, cursor)
        for version in versions:
            snapshot = self.snapshot(version)
            with connection(self.database, write=True) as db:
                current = get_value(db, "cursor")
                if current != cursor:
                    return  # 다른 감시기가 먼저 처리했다. 다음 조회에서 이어간다.
                inserted = db.execute("INSERT OR IGNORE INTO approvals VALUES (?, ?)",
                                      (snapshot["id"], json.dumps(snapshot)))
                if not inserted.rowcount and not baseline:
                    continue
                if not baseline:
                    self.record(db, current, snapshot)
                if snapshot.get("page_id"):
                    db.execute("""
                        INSERT INTO pages VALUES (?, ?, '승인됨')
                        ON CONFLICT(id) DO UPDATE SET status=excluded.status
                    """, (snapshot["page_id"], snapshot["page"]))
                elif snapshot.get("input_error"):
                    db.execute("UPDATE pages SET status=? WHERE name=?",
                               ("확인 필요", snapshot["page"]))
                if not current or current["id"] != snapshot["id"]:
                    set_value(db, "previous", current)
                set_value(db, "cursor", snapshot)
                set_value(db, "initialized", True)
                cursor = snapshot
        with connection(self.database, write=True) as db:
            set_value(db, "initialized", True)
            if deployed and baseline:
                if not versions:
                    set_value(db, "cursor", None)
                    set_value(db, "previous", None)
                set_value(db, initialized, True)
            set_value(db, "error", None)

    def record(self, db, previous, approved, *, new_approval=True):
        change = dict(self.change)
        change.update(
            triggered_by="figma_approved_version_registered",
            approved_at=approved["created_at"],
            previous_path=previous["path"] if previous else "approved-cache/unavailable.svg",
            approved_path=approved["path"],
            change_summary=approved["description"] or approved["label"],
            evidence={"figma_url": approved["url"], "figma_version_label": approved["label"]},
        )
        unity = self.unity_watch.latest() if self.unity_watch else None
        if self.deployment_floor is not None and not (self.unity_watch.export / "manifest.json").is_file():
            unity = None
        waiting = self.deployment_floor is not None and not (unity and unity.get("exported_at"))
        inspection = inspect_release(change, self.mock_dir, waiting_for_unity=waiting)
        totals = {status: 0 for status in status_labels}
        rows = []
        for result in inspection.results:
            surface = inspection.surfaces[result["slot"]]
            totals[result["status"]] += 1
            rows.append({**result, **{k: surface[k] for k in ("label", "owner", "evidence_url")}})
        has_message = db.execute("SELECT 1 FROM reports LIMIT 1").fetchone()
        handoff = dict(action="update" if has_message else "publish",
                       release_id=change["release_id"], item=change["item"],
                       file_key=self.file_key, channel_id=self.channel_id,
                       checked_at=inspection.checked_at, previous=previous, approved=approved,
                       change_summary=change["change_summary"], total=len(rows), counts=totals,
                       rows=rows, new_approval=new_approval, observation_source="unity_project" if self.unity_watch else "local_mock",
                       unity=unity, waiting_for_unity=waiting, agreement_status="미수집",
                       notices=self.notice_watch.latest() if self.notice_watch else None)
        db.execute("INSERT INTO reports(version, inspection, handoff) VALUES (?, ?, ?)",
                   (approved["id"], json.dumps(asdict(inspection)), json.dumps(handoff)))

    def recheck(self):
        with connection(self.database, write=True) as db:
            if db.execute("SELECT 1 FROM reports LIMIT 1").fetchone():
                self.record(db, get_value(db, "previous"), get_value(db, "cursor"), new_approval=False)

    def observation_changed(self):
        """관측 그림이 달라졌을 때 검사한다. 승인 기준을 아직 못 읽었으면 거짓을 돌려준다.

        감시를 켠 뒤 새 승인이 없으면 이전 승인본을 모른다. 구버전이 남았는지 말하려면
        필요하므로 승인 이력에서 바로 앞의 것을 찾아 둔다.
        """
        with connection(self.database) as db:
            ready = get_value(db, "initialized")
            cursor, previous = get_value(db, "cursor"), get_value(db, "previous")
            reported = db.execute("SELECT 1 FROM reports LIMIT 1").fetchone()
        if not ready or not cursor:
            return False
        if reported:
            self.recheck()
            return True
        if previous is None:
            versions = self.client.approvals(self.prefix, self.approver_id)
            ids = [version["id"] for version in versions]
            place = ids.index(cursor["id"]) if cursor["id"] in ids else 0
            if place:
                previous = self.snapshot(versions[place - 1])
        with connection(self.database, write=True) as db:
            if get_value(db, "cursor") != cursor:
                return False  # 그사이 새 승인이 들어왔다. 다음 확인에서 새 기준으로 검사한다.
            set_value(db, "previous", previous)
            self.record(db, previous, cursor, new_approval=False)
        return True

    def baseline_matches(self, approved):
        """첫 승인 기준과 관측 복사본을 대조한다. 검사 및 게시 이력은 만들지 않는다."""
        change = dict(self.change, previous_path=approved["path"], approved_path=approved["path"])
        results = inspect_release(change, self.mock_dir).results
        # 이전본과 승인본이 같은 파일이라 영역 분석은 바뀐 칸을 찾지 못한다. 전체 픽셀 비교만 쓴다.
        return sum(row["pixel_status"] == "match" for row in results), len(results)

    def results_after(self, after):
        with connection(self.database) as db:
            rows = db.execute("SELECT id, handoff FROM reports WHERE id>? ORDER BY id LIMIT 100",
                              (after,))
            return [dict(json.loads(row["handoff"]), sequence=row["id"]) for row in rows]

    def view(self):
        with connection(self.database) as db:
            db.execute("BEGIN")
            pages = [dict(row) for row in db.execute("SELECT * FROM pages ORDER BY name, id")]
            cursor = get_value(db, "cursor")
            error = get_value(db, "error")
            if cursor and cursor.get("input_error"):
                error = error or cursor["input_error"]
            saved = db.execute("SELECT inspection FROM reports ORDER BY id DESC LIMIT 50").fetchall()
        inspections = [Inspection(**json.loads(row[0])) for row in saved]
        history = [(run.checked_at, run.results) for run in inspections]
        return pages, cursor, error, inspections[0] if inspections else None, history

    def notify(self, version_id):
        """새 승인 알림을 받았다. 다음 조회를 기다리지 않고 바로 확인하게 한다."""
        self._awaited = version_id
        self._wake.set()

    def _catch_up(self, stop):
        """알림이 버전 목록보다 먼저 올 수 있다. 그 버전이 보일 때까지 잠깐 다시 확인한다."""
        awaited, self._awaited = self._awaited, None
        for _ in range(3):
            if not awaited:
                return
            with connection(self.database) as db:
                if db.execute("SELECT 1 FROM approvals WHERE id=?", (awaited,)).fetchone():
                    return
            if stop.wait(5):
                return
            self.poll()

    def _pause(self, stop, interval):
        """다음 조회까지 쉰다. 웹훅이 살아 있으면 놓친 알림에 대비한 확인만 드물게 한다."""
        waited = 0
        while not stop.is_set() and waited < (max(interval, 600) if self.push_ready else interval):
            if self._wake.wait(1):
                return
            waited += 1

    def run(self, stop, interval):
        while not stop.is_set():
            self._wake.clear()
            try:
                self.poll()
                self._catch_up(stop)
            except (FigmaError, OSError, ValueError, KeyError, sqlite3.Error) as error:
                message = f"확인 필요 · {error}"
                print(message, flush=True)
                with connection(self.database, write=True) as db:
                    set_value(db, "error", message)
                stop.wait(max(interval, min(getattr(error, "retry_after", 0), longest_pause)))
            else:
                self._pause(stop, interval)
