import json
import subprocess
import tempfile
import threading
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import debate
from tracky import debate_costs
from tracky.debate_report import render


def sample_packet():
    return dict(demo={"샘플": "시연 표"}, notes={"내부": "INTERNAL"}, costs="TIME MODEL",
                sources={"도구": ["SOURCE", "https://example.org"]}, collected="today", revision="abc")


def response(prompt, schema):
    author, = [key for key, name in debate.roles.items() if f"네 역할은 {name}({key})" in prompt]
    if schema == debate.opening:
        return dict(issue="문제", evidence="상점 목록", impact="재확인", proposal=f"원안-{author}", avoid="근거 누락")
    if "votes" not in schema["properties"]:
        return {key: dict(claim="주장", agree="동의", objection=f"반론-{author}-{key}", missed_cost="연락",
                          revision="원문 연결") for key in debate.roles if key != author}
    votes = {}
    for key in debate.roles:
        action = "5회차 반영" if key == "operator" else "반대"
        if key == "alternative" and author != "operator":
            action = "한계 명시"
        votes[key] = dict(action=action, reason="가림 확인", stance="변경", change="대체 도구의 연락 비용 수용")
    return dict(takeaway="담당자 배정까지 시간을 재자.", votes=votes)


class DebateTest(unittest.TestCase):
    def test_examples_follow_real_review_and_slack_formatters(self):
        examples = debate.collect_examples()
        hat = debate.anonymous_demo(examples)["달빛 모자"]
        for fragment in ("상점 목록 | 담당 역할 1 | 미반영", "상점 상세 | 담당 역할 2 | 반영 완료",
                         "공지 | 담당 역할 3 | 부분 반영", "배너 | 담당 역할 3 | 확인 필요"):
            self.assertIn(fragment, hat)
        for fragment in ("상세의 새 그림을 추가해도 목록은 확인 필요", "새 그림은 반영 완료", "옛 그림은 미반영"):
            self.assertIn(fragment, examples["가림"])
        for fragment in ("게임 담당 | ❌ 미반영", "공지 담당 | 🔺 수정 필요"):
            self.assertIn(fragment, examples["하늘 안경"])
        self.assertIn("다음 배포 확정 (이번 배포에서 정정)", examples["일정"])
        self.assertIn("상세 이미지의 판정은 미반영", examples["일정"])
        self.assertTrue(all(n in str(debate.research_notes()) for n in "①②③④⑤⑥⑦⑧"))

    def test_parallel_independence_barriers_counts_and_classification(self):
        barrier = threading.Barrier(3)
        prompts = []

        def ask(prompt, schema):
            barrier.wait(timeout=5)
            prompts.append(prompt)
            if schema == debate.opening:
                self.assertNotIn("원안-", prompt)
                if "네 역할은 처음 보는 사람" in prompt:
                    for secret in ("INTERNAL", "TIME MODEL", "SOURCE", "반론-"):
                        self.assertNotIn(secret, prompt)
            else:
                for role in debate.roles:
                    self.assertIn("원안-" + role, prompt)
                if "votes" in schema["properties"]:
                    for writer in debate.roles:
                        for peer in debate.roles:
                            if writer != peer:
                                self.assertIn(f"반론-{writer}-{peer}", prompt)
                else:
                    self.assertNotIn("반론-", prompt)
            return response(prompt, schema)

        packet = sample_packet()
        first, second, third = history = debate.conduct(packet, ask)
        self.assertEqual((len(prompts), len(first), sum(map(len, second.values())),
                          sum(len(v["votes"]) for v in third.values())), (9, 3, 6, 9))
        report = render(packet, history, debate.roles, Path("test-report.md"))
        self.assertIn("운영자 → 대체재", report)
        self.assertIn("대체재 → 운영자", report)
        self.assertIn("| 전원 동의 | 5회차 반영 |", report)
        self.assertIn("| 전원 반대 | 반대 |", report)
        self.assertIn("| 이견 | 팀 판단 필요 |", report)

    def test_resume_keeps_successful_peers_and_frozen_evidence(self):
        packet = sample_packet()
        calls = []

        def interrupted(prompt, schema):
            calls.append(prompt)
            if "네 역할은 운영자" in prompt and schema != debate.opening:
                raise subprocess.TimeoutExpired("codex", 300)
            return response(prompt, schema)

        with tempfile.TemporaryDirectory() as temp, patch.object(debate, "root", Path(temp)):
            output = Path(temp) / "report.md"
            with patch.object(debate, "evidence_for", return_value=packet), patch.object(
                    debate, "codex_answer", side_effect=lambda p, s, **kw: interrupted(p, s)):
                with self.assertRaisesRegex(RuntimeError, "2라운드 운영자"):
                    debate.execute(output, False, [], retries=0)
            self.assertEqual(len(calls), 6)
            self.assertFalse(output.exists())
            state = json.loads((debate.work_folder(output) / "state.json").read_text(encoding="utf8"))
            self.assertEqual(set(state["completed"]["2"]), {"viewer", "alternative"})
            self.assertNotIn("3", state["completed"])
            calls.clear()

            def retry(prompt, schema):
                calls.append(prompt)
                return response(prompt, schema)

            with patch.object(debate, "evidence_for", side_effect=AssertionError), patch.object(
                    debate, "codex_answer", side_effect=lambda p, s, **kw: retry(p, s)):
                debate.execute(output, True, [])
                self.assertEqual(len(calls), 4)
                with patch.object(debate, "current_revision", return_value="later-commit"), patch.object(
                        debate, "collect_examples", return_value={"샘플": "새 시연 표"}):
                    debate.execute(output, True, [])
                self.assertEqual(len(calls), 4)
            report = output.read_text(encoding="utf8")
            self.assertIn("팀 판단 필요", report)
            self.assertIn("샘플 달라짐", report)
            with self.assertRaises(ValueError):
                debate.execute(output, False, [])

    def test_background_worker_retries_only_the_missing_answer(self):
        calls = []

        def fail_once(prompt, schema, **kwargs):
            calls.append(prompt)
            if schema == debate.opening and "네 역할은 처음 보는 사람" in prompt and calls.count(prompt) == 1:
                raise RuntimeError("일시적 API 오류")
            return response(prompt, schema)

        with tempfile.TemporaryDirectory() as temp, patch.object(debate, "root", Path(temp)):
            output = Path(temp) / "report.md"
            with patch.object(debate, "evidence_for", return_value=sample_packet()), patch.object(
                    debate, "codex_answer", side_effect=fail_once):
                debate.execute(output, False, [])
            self.assertTrue(output.is_file())
            self.assertEqual((len(calls), len(set(calls))), (10, 9))

    def test_same_report_is_locked_and_crash_lock_releases(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            with debate.exclusive(folder):
                with self.assertRaises(RuntimeError), debate.exclusive(folder):
                    self.fail("two simultaneous coordinators")
            with debate.exclusive(folder):
                pass

    def test_missing_invalid_and_api_errors_block_next_round(self):
        for wrong in ({}, {"extra": True}, {k: " " for k in debate.opening["properties"]}):
            with self.subTest(wrong=wrong), self.assertRaisesRegex(RuntimeError, "1라운드"):
                debate.conduct(sample_packet(), lambda p, s: wrong)
        with self.assertRaises(ValueError):
            debate.validate(dict(action="자동 배포", reason="설명", change="설명", stance="유지"), debate.vote)
        with patch("debate.shutil.which", return_value="codex"), patch("debate.subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 1, stderr=b"API unavailable")
            with self.assertRaisesRegex(RuntimeError, "API unavailable"):
                debate.codex_answer("sample", debate.opening)
            run.return_value = subprocess.CompletedProcess([], 0, stderr=b"")
            with self.assertRaises(FileNotFoundError):
                debate.codex_answer("sample", debate.opening)

    def test_scenarios_include_maintenance_boundaries_and_false_alarm_cost(self):
        basic = debate_costs.calculate({})
        self.assertEqual((basic["tracky"], basic["minimum"], basic["net"][10]),
                         (Decimal("3.15"), 4, Decimal("18.50")))
        self.assertIsNone(debate_costs.calculate(debate_costs.examples[1])["minimum"])
        self.assertIn("12.5%", debate_costs.describe([{"recheck_rate": 0.125}]))
        exact = debate_costs.calculate({"daily_maintenance": 5.7, "daily_changes": [0, 2]})
        self.assertEqual((exact["minimum"], exact["net"][2], exact["net"][0]), (3, 0, Decimal("-5.7")))
        for invalid in ({"recheck_rate": 1.1}, {"false_alarm_minutes": -1}, {"daily_changes": [2.5]},
                        {"manual_check": float("nan")}, {"typo": 1}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                debate_costs.calculate(invalid)

    def test_cli_timeout_keeps_only_a_complete_valid_final_message(self):
        answer = {key: "시연 표 근거" for key in debate.opening["properties"]}

        def wrote_final(command, *, cwd, stdin, **kwargs):
            self.assertEqual(stdin.read().decode("utf-8"), "입력")
            (cwd / "answer.json").write_text(json.dumps(answer), encoding="utf-8")
            raise subprocess.TimeoutExpired(command, 1)

        with patch("debate.shutil.which", return_value="codex"), patch("debate.subprocess.run", side_effect=wrote_final):
            self.assertEqual(debate.codex_answer("입력", debate.opening, timeout=1), answer)
            answer.pop("proposal")
            with self.assertRaises(ValueError):
                debate.codex_answer("입력", debate.opening, timeout=1)

    def test_evidence_only_never_calls_codex(self):
        with patch("sys.argv", ["debate.py", "--evidence-only"]), patch("debate.conduct") as run:
            with patch("builtins.print"):
                debate.main()
            run.assert_not_called()

    def test_background_propagates_resume_and_writes_log(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(debate, "root", Path(temp)):
            out = str(Path(temp) / "test report.md")
            with patch("sys.argv", ["debate.py", "--background", "--resume", out]), patch(
                    "debate.subprocess.Popen") as launch, patch("builtins.print"):
                debate.main()
            command = launch.call_args.args[0]
            self.assertEqual(command[-2:], ["--resume", str(Path(out).resolve())])
            self.assertTrue((debate.work_folder(Path(out)) / "run.log").is_file())


if __name__ == "__main__":
    unittest.main()
