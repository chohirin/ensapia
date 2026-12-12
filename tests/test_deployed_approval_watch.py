import json
import shutil

import pytest

from deployed_review import Deployment
from tests.test_figma_watch import FigmaTransport, approval
from tests.test_unity_watch import FakeUnity, hat
from tracky.figma_client import FigmaClient
from tracky.figma_watch import connection, get_value, set_value
from tracky.review_inspection import mock_dir
from tracky.slack_publisher import SlackClient, SlackError
from tracky_status import read_status
from unity_transfer import pack


class Slack:
    marker = "inspection-" + "9" * 32
    old_id = "100.123"
    new_id = "200.456"

    def __init__(self):
        self.messages = {}
        self.posts = []
        self.updates = []
        self.failure = None
        self.lose_ack = False

    def call(self, method, params, *, write=False):
        if method == "auth.test":
            return dict(user_id="UAPP", bot_id="BAPP", team_id="TEAM")
        assert params["channel"] == "CDEV"
        if method == "conversations.history":
            if self.failure:
                raise SlackError(self.failure)
            messages = list(self.messages.values())
            if "latest" in params:
                messages = [m for m in messages if m["ts"] == params["latest"]]
            return {"messages": messages}
        if method == "chat.getPermalink":
            return {"permalink": "https://team.slack.com/archives/CDEV/p" + params["message_ts"].replace(".", "")}
        if method == "chat.postMessage":
            self.posts.append(params)
            self.messages[self.new_id] = dict(params, ts=self.new_id, user="UAPP")
            if self.lose_ack:
                raise SlackError("timeout")
            return dict(ts=self.new_id, channel="CDEV")
        if method == "chat.update":
            assert params["ts"] in self.messages
            self.updates.append(params["ts"])
            self.messages[params["ts"]].update(params)
            return {"ok": True}
        raise AssertionError(method)


@pytest.fixture
def service(tmp_path, monkeypatch):
    samples = shutil.copytree(mock_dir, tmp_path / "samples")
    change = json.loads((samples / "change.json").read_text())
    item, release = change["item"]["id"], change["release_id"]
    settings = dict(channel="CDEV", file="file", item=item, release=release,
                    publisher_db="images.CDEV.slack.sqlite3")
    (tmp_path / "tracky.json").write_text(json.dumps(dict(team="TEAM", tables=[settings])))
    figma = FigmaTransport()
    prefix = f"검수 승인/{release}/{item}/"
    def version(number):
        return dict(approval(number), label=prefix + f"v{number}")
    figma.versions[:] = [version(2), version(1)]
    monkeypatch.setattr(FigmaClient, "read", lambda self, url, authenticated: figma.read(url, authenticated))
    slack = Slack()
    monkeypatch.setattr(SlackClient, "call", lambda self, *args, **kwargs: slack.call(*args, **kwargs))
    env = dict(TRACKY_VIEW_PASSWORD="v"*25, TRACKY_OPERATOR_PASSWORD="o"*25, TRACKY_UPLOAD_TOKEN="u"*25,
               TRACKY_PUBLISH="true", TRACKY_PUBLIC_URL="https://team.example", FIGMA_TOKEN="fake",
               SLACK_BOT_TOKEN="fake", SLACK_APP_TOKEN="fake")
    return lambda: Deployment(tmp_path, env), slack, lambda: figma.versions.insert(0, version(3))


def tick(app):
    app.poll_once()
    app.publisher.poll()


@pytest.mark.parametrize("state", ["existing", "first", "deleted", "discover_existing"])
def test_approval_posts_or_updates_once_across_restart(service, state, tmp_path):
    start, slack, approve = service
    app = start()
    if state in ("existing", "deleted"):
        with connection(app.publisher.database, write=True) as db:
            set_value(db, "ts", slack.old_id)
            set_value(db, "claim", {"marker": slack.marker})
    if state in ("existing", "discover_existing"):
        header = "달빛 모자 (moonlight-hat) · 2026-12-10-moonlight-hat\n이전 검사"
        slack.messages[slack.old_id] = dict(ts=slack.old_id, user="UAPP", blocks=[
            {"type":"section", "block_id": slack.marker+"-1", "text":{"text":header}}, {"type":"table"}])
    # An unrelated bot table must survive and must not be adopted.
    slack.messages["30.1"] = dict(ts="30.1", user="UAPP", blocks=[{"type":"table","block_id":"notice-agent-123"}])
    unity = FakeUnity(tmp_path / "editor")
    unity.export(list=hat(2), detail=hat(3))
    payload = pack(unity.folder, "moonlight-hat")
    if state == "existing":
        app.exports.accept(payload)
    tick(app)
    app = start()
    tick(app)
    assert app.watch.results_after(0) == []
    assert not slack.posts and not slack.updates
    approve()
    app.poll_once()
    app = start()  # report committed before Slack delivery
    tick(app)
    tick(start())
    old = state in ("existing", "discover_existing")
    ts = slack.old_id if old else slack.new_id
    assert len(slack.posts) == (0 if old else 1)
    assert slack.updates == ([ts] if old else [])
    with connection(app.publisher.database) as db:
        assert get_value(db, "ts") == ts
    report, = app.watch.results_after(0)
    assert report["approved"]["id"] == "3"
    if state == "existing":
        assert report["unity"]["exported_at"]
        assert all(row["status"] != "pending" for row in report["rows"])
    else:
        assert all(row["status"] == "pending" for row in report["rows"])
        assert "Unity 저장본 대기" in slack.messages[ts]["text"]
        assert "Unity 저장본 대기" in read_status(tmp_path)[0]
        app.exports.accept(payload)
        tick(app)
        tick(start())
        assert len(slack.posts) == (0 if old else 1)
        assert slack.updates == ([ts, ts] if old else [ts])
        assert "Unity 저장본 대기" not in slack.messages[ts]["text"]
        assert len(app.watch.results_after(0)) == 2


@pytest.mark.parametrize("failure", ["not_in_channel", "invalid_auth", "timeout"])
def test_inconclusive_history_does_not_replace_receipt(service, failure):
    start, slack, approve = service
    app = start()
    with connection(app.publisher.database, write=True) as db:
        set_value(db, "ts", slack.old_id)
    app.poll_once()
    approve()
    app.poll_once()
    slack.failure = failure
    with pytest.raises(SlackError):
        app.publisher.poll()
    # Also fail the actual lookup after a successful preflight.
    app.publisher.user_id = "UAPP"
    with pytest.raises(SlackError):
        app.publisher.poll()
    assert not slack.posts and not slack.updates
    with connection(app.publisher.database) as db:
        assert get_value(db, "ts") == slack.old_id


def test_lost_first_post_reply_is_recovered_on_restart(service):
    start, slack, approve = service
    app = start()
    tick(app)
    approve()
    slack.lose_ack = True
    with pytest.raises(SlackError):
        tick(app)
    tick(start())
    assert len(slack.posts) == 1 and not slack.updates


def test_migration_keeps_unpublished_history_as_baseline(service):
    start, slack, approve = service
    app = start()
    tick(app)
    approve()
    app.poll_once()
    # An older deployment already knew this Figma version and left an unsent report.
    with connection(app.watch.database, write=True) as db:
        db.execute("DELETE FROM state WHERE key LIKE 'deployment_%'")
    migrated = start()
    tick(migrated)
    tick(start())
    report, = migrated.watch.results_after(0)
    assert report["approved"]["id"] == "3"
    assert migrated.watch.deployment_floor == report["sequence"]
    assert not slack.posts and not slack.updates
