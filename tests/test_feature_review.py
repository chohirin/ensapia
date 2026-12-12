import json
import shutil
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.request import urlopen
from PIL import Image

from review_server import ReviewHandler
from tracky.review_history import record_inspection
from tracky.review_inspection import inspect_release, mock_dir
from tracky.review_ui import render_review
from tracky.thumbnail_compare import render_view


class FeatureRecheckTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = shutil.copytree(mock_dir, Path(self.temp.name) / "mock")
        self.change = self.read("change.json")
        self.locations = self.read("surfaces.json")
        # 이 파일은 목록과 상세 두 위치만 다룬다. 나머지 위치는 test_surface_scan이 본다.
        self.locations["surfaces"] = self.locations["surfaces"][:2]
        self.surface = self.locations["surfaces"][0]
        self.slot = self.surface["slot"]
        self.box = [28, 50, 92, 120]
        for module in ("tracky.review_inspection", "tracky.thumbnail_compare"):
            self.enter_patch(patch(module + ".mock_dir", self.root))
        self.enter_patch(patch("review_server.history_path", self.root / "history.db"))
        server = ThreadingHTTPServer(("127.0.0.1", 0), ReviewHandler)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.review_url = f"http://127.0.0.1:{server.server_port}/review"

    def enter_patch(self, context):
        context.start()
        self.addCleanup(context.stop)

    def read(self, name):
        return json.loads((self.root / name).read_text(encoding="utf8"))

    def run_review(self):
        for name, data in (("change.json", self.change), ("surfaces.json", self.locations)):
            (self.root / name).write_text(json.dumps(data), encoding="utf8")
        run = inspect_release(directory=self.root)
        history = record_inspection(run, self.root / "history.db")
        if run.results:
            self.assertIn(run.results[0]["reason"], render_review(run, history))
        self.assertEqual(len({r["slot"] for r in run.results}), len(run.results))
        with urlopen(self.review_url, timeout=3) as response:
            page = response.read().decode("utf8")
        matches = sum(r["status"] == "match" for r in run.results)
        self.assertIn(f"<strong>{matches} / {len(run.results)}</strong>", page)
        for row in run.results:
            self.assertIn(row["reason"], page.split('class="history"')[1])
        self.page = page
        return run

    def sample(self, part, conditions, **invalid):
        self.target = dict(part=part, conditions=conditions, regions={"기본": self.box})
        self.change["feature_targets"] = {self.slot: self.target}
        self.good = dict(item=self.change["item"]["id"], part=part, slot=self.slot,
                         visible=True, phase="기본", conditions=conditions, box=self.box)
        first = dict(self.good, path=self.surface["observed_path"])
        first.update(invalid)
        self.surface["observations"] = [first]
        run = self.run_review()
        self.assertEqual(run.traces[self.slot]["initial"]["status"], "mismatch")
        self.assertEqual([r["status"] for r in run.results], ["review", "match"])

    def check_versions(self):
        first = self.surface["observations"][0]
        for path, status in (("hat-v2.svg", "match"), ("hat-v1.svg", "mismatch")):
            with self.subTest(version=path):
                # 독립 관측 복사본을 같은 위치에서 매번 다시 읽는다.
                shutil.copyfile(self.root / path, self.root / "evidence.svg")
                self.surface["observations"] = [first, dict(self.good, path="evidence.svg")]
                run = self.run_review()
                self.assertEqual([r["status"] for r in run.results], [status, "match"])
                self.assertEqual(run.traces[self.slot]["attempts"][-1]["status"], status)

    def test_earmuffs(self):
        self.sample(
            "옆머리", {"귀마개": "해제"}, visible=False, obstruction="귀마개")
        self.check_versions()

    def test_list_overlay(self):
        self.sample("리본 끝", {}, visible=False, obstruction="하트 버튼")
        detail = self.locations["surfaces"][1]
        self.change["feature_targets"][detail["slot"]] = self.target
        detail["observations"] = [dict(self.good, slot=detail["slot"], path=detail["observed_path"])]
        self.surface["observations"].append(dict(self.good, slot="shop-detail", path="hat-v2.svg"))
        self.assertEqual([r["status"] for r in self.run_review().results], ["review", "match"])
        self.check_versions()

    def test_effect(self):
        self.sample("날개", {"효과": "착용"}, item="다른 헤어")
        self.check_versions()

    def test_market_reorder_and_overlay(self):
        self.sample("장식", {}, item="다른 상품")
        observations = self.surface["observations"]
        observations.append(dict(self.good, visible=False, obstruction="버튼", path="hat-v1.svg"))
        self.assertEqual(self.run_review().results[0]["status"], "review")
        observations.append(dict(self.good, path="hat-v2.svg"))
        observations.append(dict(self.good, item="다른 상품", path="hat-v1.svg"))
        row = self.run_review().results[0]
        self.assertEqual(row["status"], "match")
        for number in ("①", "②"):
            self.assertIn(number, row["reason"])
        observations[2]["path"] = "hat-v1.svg"
        self.assertEqual(self.run_review().results[0]["status"], "mismatch")

    def test_animation(self):
        self.sample("눈송이", {}, visible=False)
        self.target["regions"]["회전"] = self.box
        # 움직인 관측 좌표에서 같은 문양을 추출한다.
        for path, expected in (("hat-v2.svg", "match"), ("hat-v1.svg", "mismatch")):
            svg = (self.root / path).read_text(encoding="utf8")
            start = svg.index(">") + 1
            moved = svg[:start] + '<g transform="translate(8 0)">' + svg[start:].replace("</svg>", "</g></svg>")
            (self.root / "frame.svg").write_text(moved, encoding="utf8")
            self.surface["observations"] = [dict(self.good, path="hat-v2.svg")]
            self.assertEqual(self.run_review().results[0]["status"], "review")
            self.surface["observations"].append(dict(self.good, phase="회전", path="frame.svg",
                                                     box=[36, 50, 100, 120]))
            self.assertEqual(self.run_review().results[0]["status"], expected)

    def test_lighting(self):
        self.sample("잔머리", {"대비": "확보"}, visible=False)
        self.check_versions()
        self.target.update(part="머리색", conditions={"조명": "승인 조명"})
        self.good.update(part="머리색", conditions=self.target["conditions"])
        self.surface["observations"] = [dict(self.good, path="hat-v2.svg", conditions={"조명": "어두움"})]
        self.assertEqual(self.run_review().results[0]["status"], "review")
        self.check_versions()


    def observe(self, **fields):
        self.surface["observations"] = [dict(self.good, **fields)]
        return self.run_review().results[0]

    def test_position_relative_to_face(self):
        self.sample("눈", {}, visible=False)
        old_box, new_box = [20, 40, 30, 50], [60, 40, 70, 50]
        self.target.update(attribute="position", regions={"기본": new_box},
                           previous_regions={"기본": old_box},
                           anchors={"previous": [10, 10], "approved": [10, 10]})
        for role, box in (("previous", old_box), ("approved", new_box)):
            path = role + ".png"
            self.change[role + "_path"] = path
            im = Image.new("RGB", (256, 256))
            im.paste("white", box)
            im.save(self.root / path)
        for x, expected in ((80, "match"), (40, "mismatch"), (50, "review")):
            box = [x, 40, x + 10, 50]
            im = Image.new("RGB", (256, 256))
            im.paste("white", box)
            im.save(self.root / "face.png")
            row = self.observe(path="face.png", box=box, anchor=[30, 10])
            self.assertEqual(row["status"], expected)
            self.assertIn("③", row["reason"])

    def test_loading_and_saved_state(self):
        self.sample("나무", {"화면": "저장 후 홈"}, state="editing")
        for state in ("loading", "editing", "inactive"):
            row = self.observe(path="hat-v1.svg", state=state)
            self.assertEqual(row["status"], "review")
            self.assertIn("④", row["reason"])
        self.check_versions()

    def test_display_size(self):
        self.sample("리본", {}, visible=False)
        self.target.update(display_size=[1, 1], regions={"기본": [0, 0, 4, 4]})
        self.good["box"] = [0, 0, 4, 4]
        for role, x in (("approved", 1), ("previous", 2)):
            path = role + ".png"
            self.change[role + "_path"] = path
            im = Image.new("RGB", (256, 256))
            im.putpixel((x, 1), (255, 255, 255))
            im.save(self.root / path)
            im.save(self.root / ("observed-" + path))
        for role, expected in (("approved", "match"), ("previous", "mismatch")):
            path = "observed-" + role + ".png"
            self.assertEqual(self.observe(path=path)["status"], "review")
            self.assertIn("⑤", self.page)
            self.assertEqual(self.observe(path=path, source="surface_asset")["status"], expected)

    def test_scope_and_variants(self):
        self.sample("리본", {}, visible=False)
        required = dict(state="required", request="변경 요청 12", composition="구성표 3")
        self.change["scope"] = {self.slot: dict(required, variants=["레드"]),
                                "shop-detail": dict(required, state="excluded")}
        self.change["feature_targets"][self.slot] = {"variants": {"레드": self.target, "그린": self.target}}
        self.surface["observations"] = [dict(self.good, variant="레드", path="hat-v2.svg"),
                                        dict(self.good, variant="그린", path="hat-v1.svg")]
        self.assertEqual([r["status"] for r in self.run_review().results], ["match"])
        self.assertIn("1 / 1", self.page)
        self.assertIn("적용 제외", self.page)
        self.change["scope"][self.slot]["variants"].append("그린")
        self.assertEqual(self.run_review().results[0]["status"], "mismatch")
        self.change["scope"]["shop-detail"].pop("request")
        self.assertEqual([r["status"] for r in self.run_review().results], ["mismatch", "review"])
        self.change["scope"] = {s: dict(required, state="excluded") for s in (self.slot, "shop-detail")}
        self.assertEqual(self.run_review().results, [])
        self.assertIn("0 / 0", self.page)
        self.assertNotIn("<span>전체 반영 완료</span>", self.page)

    def test_reference_identity(self):
        self.sample("소매", {}, visible=False)
        self.target["reference_requirement"] = dict(format="게임 의상", previous="v1", approved="v2")
        refs = self.target["references"] = {}
        for role, version in (("approved", "v2"), ("previous", "v1")):
            refs[role] = dict(item=self.good["item"], slot=self.slot, format="게임 의상", role=role,
                              path=self.change[role + "_path"], version=version)
        for field in ("format", "item", "slot", "version", "path", "role"):
            value = refs["approved"][field]
            refs["approved"][field] = "참고 그림"
            row = self.observe(path="hat-v2.svg")
            self.assertEqual(row["status"], "review")
            self.assertIn("기준본 확인 필요", row["reason"])
            refs["approved"][field] = value
        self.assertEqual(self.observe(path="hat-v2.svg")["status"], "match")
        self.assertEqual(self.observe(path="hat-v1.svg")["status"], "mismatch")

    def test_pose_order(self):
        self.sample("도구", {}, visible=False)
        self.change["previous_path"] = self.change["approved_path"]
        self.target.update(attribute="sequence", regions={"모자": self.box, "지팡이": [95, 160, 159, 230]},
                           previous_order=["지팡이", "모자"], approved_order=["모자", "지팡이"])
        frames = [dict(self.good, box=box, phase=name, path="hat-v2.svg")
                  for name, box in self.target["regions"].items()]
        self.surface["observations"] = frames
        self.assertEqual(self.run_review().results[0]["status"], "review")
        for frame, index in zip(frames, [2, 1]):
            frame.update(take="체험1", index=index)
        self.assertEqual(self.run_review().results[0]["status"], "review")
        # 자세마다 해당 도구만 나타나는 독립 관측 프레임을 만든다.
        approved = render_view(self.root / "hat-v2.svg")
        for n, frame in enumerate(frames):
            box = frame["box"]
            im = Image.new("RGBA", (256, 256))
            im.paste(approved.crop(box), box)
            frame["path"] = f"pose-{n}.png"
            im.save(self.root / frame["path"])
        self.assertEqual(self.run_review().results[0]["status"], "mismatch")
        frames[0]["index"] = 0
        self.assertEqual(self.run_review().results[0]["status"], "match")
        frames[1]["take"] = "체험2"
        self.assertEqual(self.run_review().results[0]["status"], "review")
