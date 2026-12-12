import json
import os
import subprocess
from decimal import Decimal
from unittest.mock import patch

import pytest

import debate
from tracky import debate_costs, debate_trust as trust
from tracky.debate_probes import local_observations
from tracky.debate_trust_report import render_trust


def fill(schema):
    if schema["type"] == "object":
        return {key: fill(value) for key, value in schema["properties"].items()}
    return schema.get("enum", ["합성 근거"])[0]


def packet():
    return trust.evidence([{"name": "DO-NOT-SHARE-PROJECT"}], "fixture", "today")


def test_synthetic_faults_are_downstream_measurements_only():
    with patch("socket.socket.connect", side_effect=AssertionError("network")):
        assert trust.misassigned_notice_owner() == (True, True)
        assert local_observations() == {
            "digit": "미반영", "grade": "미반영", "unknown_name": "확인 필요", "other_valid_name": "반영 완료",
            "proposal_filtered": True, "proposal_accepted": True, "negative_accepted": True, "latest": "80",
            "stale": "100", "cancelled": "100", "outsider": True, "orphan": False, "with_parent": True,
            "conflict": "80", "invented": "777", "unknown_id_filtered": True, "read_error": True,
            "notice_on_error": "반영 완료", "image_on_error": "합의 확인 불가",
            "restricted_summary": True, "restricted_link": True}


def test_all_topics_mandatory_and_every_original_receives_three_votes():
    calls = []

    def ask(prompt, schema):
        assert "DO-NOT-SHARE" not in prompt
        calls.append(prompt)
        answer = fill(schema)
        if "votes" in answer and "역할 대체재." in prompt:
            answer["votes"]["operator_security"]["action"] = "반대"
        return answer

    sample = packet()
    history = debate.conduct(sample, ask)
    assert len(calls) == 9
    assert all(set(v) == set(trust.topics) for v in history[0].values())
    assert sum(map(len, history[1].values())) == 6
    assert sum(len(v["votes"]) for v in history[2].values()) == 27
    for role in debate.roles:
        _, schema = debate.question(role, sample, [])
        broken = fill(schema)
        del broken["sharing"]
        with pytest.raises(ValueError):
            debate.validate(broken, schema)
        broken = fill(schema)
        broken["sharing"]["case"] = "L1"
        with pytest.raises(ValueError):
            debate.validate(broken, schema)
    report = render_trust(sample, history, debate.roles)
    assert "팀 판단 필요 1개" in report and "5회차 반영 8개" in report
    assert "DO-NOT-SHARE" not in report
    assert all(f"| {key} " in report for key in sample["catalog"])
    updated = render_trust(sample, history, debate.roles, ("latest", [], sample["observations"]["T2·L9"]))
    assert "머지 후 최신 코드" in updated and "알림 초안에 질문자 멘션 포함 예" in updated


@pytest.mark.parametrize("text", ["@sample-member", "dummy@example.invalid", "https://fixture.invalid/internal",
                                  "sk-" + "testonly0000000000000", "xoxb-" + "0000000",
                                  "C:\\Users\\synthetic", "Bearer syntheticAAAAAA", "010-0000-0000",
                                  "C00000000", "fixture.slack.com/archives/sample", "data:image/png;base64,test"])
def test_sensitive_answers_rejected_before_persistence_or_peer_prompts(text):
    completed = {}
    with pytest.raises(RuntimeError) as exc:
        debate.conduct(packet(), lambda p, s: {**fill(s), "security": {**fill(s)["security"], "issue": text}},
                       completed=completed)
    assert text not in str(exc.value) and completed == {"1": {}}


def test_checkpoint_excludes_labels_and_detects_tampering_before_model_call(tmp_path):
    out = tmp_path / "synthetic.md"
    cfg = [{"name": "DO-NOT-SHARE-PROJECT"}]
    with patch.object(debate, "root", tmp_path), patch.object(debate, "codex_answer",
            side_effect=lambda p, s, **kw: fill(s)) as ask:
        debate.execute(out, False, cfg, enterprise=True)
        assert ask.call_count == 9
        checkpoint = debate.work_folder(out) / "state.json"
        text = checkpoint.read_text(encoding="utf8")
        assert str(tmp_path) not in text and "DO-NOT-SHARE" not in text
        assert "DO-NOT-SHARE" not in out.read_text(encoding="utf8")
        debate.execute(out, True, [])
        assert ask.call_count == 9
        checkpoint.write_text(text.replace("합성 근거", "임의 편집", 1), encoding="utf8")
        with pytest.raises(ValueError, match="무결성"):
            debate.execute(out, True, [])
        assert ask.call_count == 9


def test_cli_excludes_service_credentials_and_raw_error_text():
    secret = "synthetic-error-do-not-log"
    def invoke(cmd, **kwargs):
        assert all(k not in kwargs["env"] for k in ("SLACK_BOT_TOKEN", "FIGMA_TOKEN", "OPENAI_API_KEY"))
        assert "read-only" in cmd and "--ignore-user-config" in cmd
        return subprocess.CompletedProcess(cmd, 1, stdout=b"", stderr=secret.encode())
    with patch.dict(os.environ, dict(SLACK_BOT_TOKEN=secret, FIGMA_TOKEN=secret, OPENAI_API_KEY=secret)), \
         patch("debate.shutil.which", return_value="codex"), patch("debate.subprocess.run", side_effect=invoke), \
         pytest.raises(RuntimeError) as exc:
        debate.codex_answer("fixture", debate.opening)
    assert secret not in str(exc.value)


def test_stream_requires_completed_turn_and_valid_structured_final_message(tmp_path):
    answer = fill(debate.opening)
    event = json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": json.dumps(answer)}})
    stream = (event + '\n{"type":"turn.completed"}').encode()
    assert debate.final_cli_message(tmp_path, stream, debate.opening) == answer
    with pytest.raises(FileNotFoundError):
        debate.final_cli_message(tmp_path, event.encode(), debate.opening)


def test_modified_legacy_demo_cannot_leave_workspace():
    with patch.object(debate, "collect_examples", return_value={"sample": "DO-NOT-SHARE-PROJECT"}), \
         pytest.raises(ValueError, match="합성 자료"):
        debate.evidence_for(debate_costs.examples)
    data = debate.evidence_for([{"name": "DO-NOT-SHARE-PROJECT"}])
    assert "DO-NOT-SHARE" not in data["costs"] and "@" not in str(data["demo"])


def test_partial_legacy_run_resumes_with_anonymous_roles(tmp_path):
    old = dict(demo=debate.collect_examples(), notes=debate.research_notes(), sources=debate.sources,
               costs=debate_costs.describe(debate_costs.examples), revision="sample", collected="fixture")
    out = tmp_path / "resume.md"
    calls = []
    sample_owners = set(debate.re.findall(r"@[A-Za-z][A-Za-z0-9_-]*", debate.pretty(old["demo"])))
    assert sample_owners

    def ask(prompt, schema, **kwargs):
        assert all(owner not in prompt for owner in sample_owners)
        calls.append(prompt)
        return fill(schema)

    with patch.object(debate, "root", tmp_path), patch.object(debate, "codex_answer", side_effect=ask):
        path = debate.work_folder(out) / "state.json"
        state = dict(format=1, output=str(out), evidence=old, completed={"1": {"operator": fill(debate.opening)}})
        debate.save_text(path, json.dumps(state))
        debate.execute(out, True, [])
        assert len(calls) == 8 and "tag" in json.loads(path.read_text(encoding="utf8"))
        saved = path.read_text(encoding="utf8")
        assert all(owner not in saved for owner in sample_owners)
        old["costs"] += " Restricted project description"
        with pytest.raises(ValueError, match="비용 형식"):
            debate.restore_legacy_sample(json.loads(json.dumps(state)))


def test_incremental_costs_and_denied_access_threshold():
    configs = json.loads((debate.root / "docs/debates/scenarios.json").read_text(encoding="utf8"))
    before, heavy, company, restricted = map(debate_costs.calculate, configs)
    assert before["net"][10] == Decimal("18.5") and heavy["minimum"] is None
    assert company["tracky"] == Decimal("4.65") and company["maintenance"] == 15
    assert company["net"][10] == Decimal("-1.5") and company["minimum"] == 12
    assert company["fee"] == 5 and restricted["minimum"] is None
    for item in ({"setup_days": 0}, {"restricted_rate": -1}, {"verify_rate": 1.1}):
        with pytest.raises(ValueError):
            debate_costs.calculate(item)
