import base64
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from deployed_exports import OldExport, RemoteExports, validate
from deployed_review import TeamHandler
from test_unity_watch import FakeUnity, hat
from tracky_env import load_env
from unity_transfer import pack, upload


class RemoteExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name)
        self.unity = FakeUnity(self.project)
        self.unity.export(list=hat(3), detail=hat(2))
        path = self.unity.folder / "manifest.json"
        manifest = json.loads(path.read_text())
        manifest["exported_at"] = "2020-01-02T00:00:00+00:00"
        path.write_text(json.dumps(manifest))

    def payload(self):
        return pack(self.unity.folder, "moonlight-hat")

    def test_two_images_are_from_one_save(self):
        manifest, blobs = validate(self.payload(), "moonlight-hat")
        rows = {s["slot"]: s for s in manifest["items"][0]["surfaces"]}
        self.assertEqual(blobs[rows["shop-list"]["image"]], hat(3))
        self.assertEqual(blobs[rows["shop-detail"]["image"]], hat(2))

    def test_partial_or_changed_export_is_not_sent(self):
        (self.unity.folder / "images/moonlight-hat-shop-detail.png").write_bytes(hat(3))
        with self.assertRaises(ValueError):
            self.payload()

    def test_invalid_bundle_cannot_replace_a_verified_pair(self):
        bundle = json.loads(self.payload())
        bundle["images"]["shop-detail"] = bundle["images"]["shop-list"]
        with self.assertRaises(ValueError):
            validate(json.dumps(bundle), "moonlight-hat")
        bundle = json.loads(self.payload())
        bundle["manifest"]["items"][0]["surfaces"].pop()
        with self.assertRaises(ValueError):
            validate(json.dumps(bundle), "moonlight-hat")

    def test_insecure_remote_origin_rejected_before_upload(self):
        with self.assertRaises(ValueError):
            upload("http://review.example", "test", self.payload())

    def test_retry_and_stale_save_survive_reopening_the_inbox(self):
        watch = Mock(change={"item": {"id": "moonlight-hat"}})
        state = self.project / "remote"
        first = self.payload()
        with patch.object(RemoteExports, "apply"):
            inbox = RemoteExports(state, watch)
            inbox.accept(first)
            committed = inbox.manifest.read_bytes()
            restarted = RemoteExports(state, watch)
            restarted.accept(first)
            self.assertEqual(restarted.manifest.read_bytes(), committed)
            stale = json.loads(first)
            stale["manifest"]["exported_at"] = "2020-01-01T00:00:00+00:00"
            with self.assertRaises(OldExport):
                restarted.accept(json.dumps(stale))
            self.assertEqual(restarted.manifest.read_bytes(), committed)

    def test_dotenv_keeps_platform_values_and_does_not_evaluate_shell(self):
        dotenv = self.project / ".env"
        dotenv.write_text("TRACKY_X=local\nTRACKY_Y=$literal\n")
        with patch.dict(os.environ, {"TRACKY_ENV_FILE": str(dotenv), "TRACKY_X": "platform"}, clear=True):
            load_env()
            self.assertEqual(os.environ["TRACKY_X"], "platform")
            self.assertEqual(os.environ["TRACKY_Y"], "$literal")


class TeamAccessTests(unittest.TestCase):
    def setUp(self):
        self.handler = object.__new__(TeamHandler)
        self.handler.server = Mock()
        self.handler.server.app.origin = "https://review.example"
        self.handler.server.app.passwords = {"viewer": "read", "operator": "write", "upload": "transfer"}
        self.handler.send_error = Mock()

    def request(self, path, username, password, origin):
        self.handler.path = path
        credentials = base64.b64encode(f"{username}:{password}".encode()).decode()
        self.handler.headers = {"Authorization": "Basic " + credentials, "Origin": origin}
        self.handler.do_POST()
        self.handler.send_error.assert_called_once_with(403)
        self.handler.server.watch.recheck.assert_not_called()
        self.handler.server.app.exports.accept.assert_not_called()

    def test_viewer_cannot_trigger_reinspection(self):
        self.request("/review", "viewer", "read", self.handler.server.app.origin)

    def test_cross_origin_operator_request_is_rejected(self):
        self.request("/review", "operator", "write", "https://unrelated.example")

    def test_browser_operator_cannot_submit_unity_upload(self):
        self.request("/unity/export", "operator", "write", self.handler.server.app.origin)
