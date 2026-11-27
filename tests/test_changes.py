from proven import trace as T
from proven.changes import derive_changes
from proven.trace import Event


def test_changes_api_supports_historical_runs(settings):
    from fastapi.testclient import TestClient
    from proven.api.app import create_app
    from proven.testing import ScriptedChat
    from conftest import make_service

    service = make_service(settings, ScriptedChat([]))
    service.trace.emit("old-run", "old-session", T.PLAN_PROPOSED, plan={"steps": [{"title": "A", "detail": "旧"}]})
    service.trace.emit("old-run", "old-session", T.PLAN_APPROVED, plan={"steps": [{"title": "A", "detail": "新"}]}, edited=True)
    app = create_app(service)
    with TestClient(app) as client:
        response = client.get("/api/runs/old-run/changes")
        assert response.status_code == 200
        assert response.json()[0]["kind"] == "plan_edit"
        assert "修改第 1 步" in client.get("/api/runs/old-run/changes.md").text
        assert client.get("/api/runs/missing/changes").status_code == 404


def event(seq: int, kind: str, **data) -> Event:
    return Event(run_id="r1", session_id="s1", seq=seq, type=kind, data=data, ts=float(seq))


def test_plan_edit_is_derived_with_before_and_after():
    before = {"understanding": "销售概况", "assumptions": ["按发票口径"], "steps": [{"title": "汇总", "detail": "按国家汇总"}]}
    after = {"understanding": "销售概况", "assumptions": ["按发票口径"], "steps": [{"title": "汇总", "detail": "按国家和年份汇总"}, {"title": "画图", "detail": "柱状图"}]}
    changes = derive_changes([
        event(1, T.PLAN_PROPOSED, plan=before),
        event(2, T.PLAN_APPROVED, plan=after, edited=True),
    ])
    assert len(changes) == 1
    change = changes[0]
    assert change["kind"] == "plan_edit"
    assert "修改第 1 步" in change["summary"] and "新增第 2 步" in change["summary"]
    assert "按国家汇总" in change["before"] and "按国家和年份汇总" in change["after"]


def test_finding_replacement_links_review_reason_and_evidence():
    changes = derive_changes([
        event(1, T.FINDING, id="F1", claim="美国占比 25.1%", evidence_id="C1"),
        event(2, T.REVIEW, issues=[{"finding_id": "F1", "rule_id": "llm", "message": "方向写反", "suggestion": "重算"}], action="redo"),
        event(3, T.FINDING, id="F2", claim="美国占比 22.46%", evidence_id="C1", replaces=["F1"]),
        event(4, T.FINDING_RETRACTED, id="F1", replaced_by="F2"),
    ])
    assert len(changes) == 1
    change = changes[0]
    assert change["kind"] == "finding_replace"
    assert "方向写反" in change["reason"]
    assert "25.1%" in change["before"] and "22.46%" in change["after"]
    assert change["targets"] == ["F1", "F2", "C1", "C1"]


def test_report_rewrite_uses_recorded_draft_and_failed_check():
    changes = derive_changes([
        event(1, T.REPORT_DRAFT, attempt=1, markdown="销售额 450.58，增长 12.3%"),
        event(2, T.CHECK, attempt=1, ok=False, unsupported=[{"number": "12.3%"}], unknown_citations=[]),
        event(3, T.REPORT, markdown="销售额 450.58 [F1]", check={"ok": True}),
    ])
    assert len(changes) == 1
    change = changes[0]
    assert change["kind"] == "report_rewrite"
    assert "12.3%" in change["reason"]
    assert "12.3%" in change["before"] and "12.3%" not in change["after"]


def test_old_report_without_draft_records_an_honest_placeholder():
    changes = derive_changes([
        event(1, T.CHECK, attempt=1, ok=False, unsupported=[{"number": "12.3%"}], unknown_citations=[]),
        event(2, T.REPORT, markdown="销售额 450.58 [F1]", check={"ok": True}),
    ])
    assert len(changes) == 1
    assert changes[0]["kind"] == "report_rewrite"
    assert "旧日志未保存报告草稿" in changes[0]["before"]
    assert "12.3%" in changes[0]["reason"]


def test_identical_report_draft_is_not_recorded_as_a_rewrite():
    changes = derive_changes([
        event(1, T.REPORT_DRAFT, attempt=1, markdown="销售额 450.58，增长 12.3%"),
        event(2, T.CHECK, attempt=1, ok=False, unsupported=[{"number": "12.3%"}], unknown_citations=[]),
        event(3, T.REPORT, markdown="销售额 450.58，增长 12.3%", check={"ok": False, "unsupported": [{"number": "12.3%"}]}),
    ])
    assert changes == []


def test_unresolved_report_rewrite_is_not_marked_applied():
    changes = derive_changes([
        event(1, T.REPORT_DRAFT, attempt=1, markdown="销售额 450.58，增长 12.3%"),
        event(2, T.CHECK, attempt=1, ok=False, unsupported=[{"number": "12.3%"}], unknown_citations=[]),
        event(3, T.REPORT, markdown="销售额 450.58，增长 12.3% [F1]", check={"ok": False, "unsupported": [{"number": "12.3%"}]}),
    ])
    assert changes[0]["status"] == "unresolved"
    assert "仍未通过" in changes[0]["title"]


def test_markdown_export_uses_safe_fences():
    from proven.changes import changes_to_markdown

    change = {"title": "报告重写", "kind": "report_rewrite", "summary": "x", "reason": "", "targets": [],
              "before": "```python\nprint(1)\n```", "after": "done"}
    md = changes_to_markdown([change])
    assert "````text" in md and "```python" in md


def test_new_lessons_are_changes():
    changes = derive_changes([
        event(1, T.REFLECTION, failures=[{"text": "比例未打印"}], added=[{"label": "L1", "text": "先打印比例再登记"}]),
    ])
    assert changes[0]["kind"] == "lesson_add"
    assert "先打印比例" in changes[0]["after"]
