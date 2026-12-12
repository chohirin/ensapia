"""저장소 루트에서 python -m unittest -v tests.test_thumbnail_compare 로 실행한다."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tracky import thumbnail_compare
from tracky.thumbnail_compare import compare_thumbnail


repo_dir = Path(__file__).resolve().parents[1]


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


class ThumbnailCompareTests(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.root = Path(temp_dir.name)
        self.mock_dir = shutil.copytree(repo_dir / "mock", self.root / "mock")
        patcher = patch.object(thumbnail_compare, "mock_dir", self.mock_dir)
        patcher.start()
        self.addCleanup(patcher.stop)
        change = read_json(self.mock_dir / "change.json")
        self.previous = change["previous_path"]
        self.approved = change["approved_path"]
        self.surfaces = read_json(self.mock_dir / "surfaces.json")["surfaces"]
        self.expected = read_json(self.mock_dir / "expected.json")

    def run_fixture(self, action):
        subprocess.run(
            [sys.executable, "-X", "utf8", str(self.mock_dir / "fixture.py"), action],
            cwd=self.root,
            check=True,
            stdout=subprocess.PIPE,
        )

    def test_same_path_through_replace_and_reset(self):
        self.run_fixture("reset")
        list_image = self.mock_dir / self.expected["initial"]["shop-list"]["observed_path"]
        protected = {
            path: path.read_bytes()
            for path in self.mock_dir.rglob("*")
            if path.is_file() and path != list_image
        }
        for phase, action, expectation in (
            ("first", None, "initial"),
            ("unchanged", None, "initial"),
            ("replace", "replace", "after_replace"),
            ("reset", "reset", "initial"),
        ):
            if action:
                self.run_fixture(action)
            for surface in self.surfaces:
                slot = surface["slot"]
                with self.subTest(phase=phase, slot=slot):
                    result = compare_thumbnail(
                        slot, self.previous, self.approved, surface["observed_path"]
                    )
                    expected = self.expected[expectation][slot]
                    self.assertEqual(
                        set(result), {"slot", "status", "reason", "approved_path", "observed_path"}
                    )
                    self.assertEqual(result["slot"], slot)
                    for field in ("status", "approved_path", "observed_path"):
                        self.assertEqual(result[field], expected[field])
                    self.assertIn(expected["reason_contains"], result["reason"])
            for path, original in protected.items():
                self.assertEqual(path.read_bytes(), original, f"{phase}: {path.name}")

    def test_observed_cases(self):
        for name, case in self.expected["cases"].items():
            with self.subTest(case=name):
                path = case["observed_path"]
                result = compare_thumbnail("shop-list", self.previous, self.approved, path)
                self.assertEqual(result["status"], case["status"])
                self.assertEqual(result["observed_path"], path)

    def test_comment_only_and_visible_mask_change(self):
        original = (self.mock_dir / self.approved).read_bytes()
        path = "cases/edited.svg"
        edited = self.mock_dir / path
        edited.write_bytes(original + b"\n<!-- pixel comparison -->")
        self.assertNotEqual(original, edited.read_bytes())
        result = compare_thumbnail("shop-list", self.previous, self.approved, path)
        self.assertEqual(result["status"], "match")
        self.assertIn("현재 승인본", result["reason"])

        # 초승달 마스크를 벗기면 같은 위치에 꽉 찬 원이 그려진다.
        edited.write_bytes(original.replace(b' mask="url(#crescent)"', b""))
        result = compare_thumbnail("shop-list", self.previous, self.approved, path)
        self.assertEqual(result["status"], "review")

    def test_unavailable_approval_requires_review(self):
        for case in ("broken", "missing"):
            invalid = self.expected["cases"][case]["observed_path"]
            for previous, approved, observed, label in (
                (invalid, self.approved, self.approved, "이전 승인본"),
                (self.previous, invalid, self.previous, "현재 승인본"),
            ):
                with self.subTest(case=case, label=label):
                    result = compare_thumbnail("shop-detail", previous, approved, observed)
                    self.assertEqual(result["status"], "review")
                    self.assertIn(label, result["reason"])

    def test_current_approval_takes_precedence(self):
        result = compare_thumbnail("shop-detail", self.approved, self.approved, self.approved)
        self.assertEqual(result["status"], "match")

    def test_relative_paths_from_outside_checkout(self):
        # 복사한 모듈을 새 프로세스에서 import해 경로 기준 설정까지 검증한다.
        package = self.root / "tracky"
        package.mkdir()
        shutil.copy2(repo_dir / "tracky" / "__init__.py", package)
        shutil.copy2(thumbnail_compare.__file__, package)
        self.run_fixture("reset")
        with tempfile.TemporaryDirectory() as outside:
            program = (
                "from tracky.thumbnail_compare import compare_thumbnail\n"
                "import json, sys\n"
                "print(json.dumps(compare_thumbnail(*sys.argv[1:])))"
            )
            for surface in self.surfaces:
                slot = surface["slot"]
                with self.subTest(slot=slot):
                    args = [slot, self.previous, self.approved, surface["observed_path"]]
                    run = subprocess.run(
                        [sys.executable, "-c", program, *args],
                        cwd=outside,
                        env={**os.environ, "PYTHONPATH": str(self.root)},
                        check=True,
                        capture_output=True,
                    )
                    result = json.loads(run.stdout)
                    self.assertEqual(result["status"], self.expected["initial"][slot]["status"])
                    self.assertEqual(result["observed_path"], surface["observed_path"])
                    self.assertEqual(result["approved_path"], self.approved)


if __name__ == "__main__":
    unittest.main()
