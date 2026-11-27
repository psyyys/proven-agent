"""Derive a human-readable change log from a run's append-only trace.

The trace remains the source of truth. This module only interprets existing events, so old runs can
be replayed without a database migration. Future report drafts are recorded explicitly, allowing the
change log to show the actual before/after text instead of only the failed check.
"""

from __future__ import annotations

import json
import re
from typing import Any, Iterable

from .trace import Event
from . import trace as T

CHANGE_KINDS = ("plan_edit", "finding_replace", "report_rewrite", "lesson_add")


def _plan_text(plan: dict[str, Any] | None) -> str:
    if not plan:
        return "（无计划）"
    lines = [f"理解：{plan.get('understanding', '')}"]
    if plan.get("assumptions"):
        lines.append("假设：" + "；".join(plan["assumptions"]))
    for i, step in enumerate(plan.get("steps") or [], 1):
        lines.append(f"{i}. {step.get('title', '')} · {step.get('detail', '')}")
    return "\n".join(lines)


def _plan_summary(before: dict[str, Any] | None, after: dict[str, Any] | None) -> str:
    old_steps = (before or {}).get("steps") or []
    new_steps = (after or {}).get("steps") or []
    changes: list[str] = []
    for i in range(max(len(old_steps), len(new_steps))):
        old = old_steps[i] if i < len(old_steps) else None
        new = new_steps[i] if i < len(new_steps) else None
        if old is None:
            changes.append(f"新增第 {i + 1} 步「{new.get('title', '')}」")
        elif new is None:
            changes.append(f"删除第 {i + 1} 步「{old.get('title', '')}」")
        elif old != new:
            changes.append(f"修改第 {i + 1} 步「{old.get('title', '')}」")
    if (before or {}).get("assumptions") != (after or {}).get("assumptions"):
        changes.append("调整分析假设")
    return "；".join(changes) or "计划内容已更新"


def _issue_text(issues: Iterable[dict[str, Any]]) -> str:
    lines = []
    for issue in issues:
        who = issue.get("rule_id") or "模型审核员"
        text = issue.get("detail") or issue.get("message") or ""
        suggestion = issue.get("suggestion")
        lines.append(f"[{who}] {issue.get('finding_id', '')}：{text}" + (f"；建议：{suggestion}" if suggestion else ""))
    return "\n".join(lines) or "审核员要求修正"


def derive_changes(events: Iterable[Event]) -> list[dict[str, Any]]:
    """Interpret plan edits, replaced findings, report rewrites and new lessons."""
    out: list[dict[str, Any]] = []
    proposed_plan: dict[str, Any] | None = None
    findings: dict[str, dict[str, Any]] = {}
    review_issues: list[dict[str, Any]] = []
    drafts: dict[int, str] = {}
    failed_checks: dict[int, dict[str, Any]] = {}

    def add(event: Event, kind: str, title: str, summary: str, *, reason: str = "", before: str = "", after: str = "",
            targets: list[str] | None = None, status: str = "applied") -> None:
        out.append(
            {
                "id": f"{event.run_id}:{event.seq}",
                "run_id": event.run_id,
                "seq": event.seq,
                "ts": event.ts,
                "kind": kind,
                "title": title,
                "summary": summary,
                "reason": reason,
                "before": before,
                "after": after,
                "targets": targets or [],
                "status": status,
            }
        )

    for event in events:
        data = event.data
        if event.type == T.PLAN_PROPOSED:
            proposed_plan = data.get("plan")
        elif event.type == T.PLAN_APPROVED and data.get("edited"):
            add(
                event,
                "plan_edit",
                "用户修改分析计划",
                _plan_summary(proposed_plan, data.get("plan")),
                reason="执行前调整步骤或分析口径",
                before=_plan_text(proposed_plan),
                after=_plan_text(data.get("plan")),
            )
        elif event.type == T.FINDING:
            finding = dict(data)
            findings[finding["id"]] = finding
        elif event.type == T.REVIEW:
            review_issues = list(data.get("issues") or [])
        elif event.type == T.FINDING_RETRACTED:
            old = findings.get(data.get("id"), {})
            new = findings.get(data.get("replaced_by"), {})
            related = [i for i in review_issues if i.get("finding_id") == old.get("id")]
            add(
                event,
                "finding_replace",
                "结论按审核意见更正",
                f"{old.get('id', '?')} → {new.get('id', '?')}",
                reason=_issue_text(related),
                before=f"{old.get('id', '?')}：{old.get('claim', '')}\n证据：{old.get('evidence_id', '')}",
                after=f"{new.get('id', '?')}：{new.get('claim', '')}\n证据：{new.get('evidence_id', '')}",
                targets=[x for x in (old.get("id"), new.get("id"), old.get("evidence_id"), new.get("evidence_id")) if x],
            )
        elif event.type == T.REPORT_DRAFT:
            drafts[int(data.get("attempt") or 1)] = data.get("markdown") or ""
        elif event.type == T.CHECK:
            failed_checks[int(data.get("attempt") or 1)] = data
        elif event.type == T.REPORT:
            first_check = failed_checks.get(1) or {}
            if not first_check.get("ok", True):
                before = drafts.get(1)
                after = data.get("markdown") or ""
                if before is not None and before == after:
                    continue
                unsupported = first_check.get("unsupported") or []
                unknown = first_check.get("unknown_citations") or []
                reason = "；".join(
                    [f"无来源数字：{', '.join(str(x.get('number')) for x in unsupported)}" if unsupported else "",
                     f"未知引用：{', '.join(unknown)}" if unknown else ""]
                ).strip("；")
                final_check = data.get("check") or failed_checks.get(2) or {}
                resolved = bool(final_check.get("ok"))
                add(
                    event,
                    "report_rewrite",
                    "报告按数字核查结果重写" if resolved else "报告重写后仍未通过核查",
                    f"修正 {len(unsupported)} 个无来源数字、{len(unknown)} 个未知引用" if resolved else f"仍有 {len(final_check.get('unsupported') or [])} 个无来源数字未解决",
                    reason=reason or "报告未通过核查",
                    before=before or "（旧日志未保存报告草稿，仅保留未通过原因与最终报告）",
                    after=after,
                    status="applied" if resolved else "unresolved",
                )
        elif event.type == T.REFLECTION:
            failures = data.get("failures") or []
            for lesson in data.get("added") or []:
                add(
                    event,
                    "lesson_add",
                    "新增经验教训",
                    lesson.get("text") or "",
                    reason="；".join(f.get("text", "") for f in failures[:3]),
                    after=f"{lesson.get('label', '')}：{lesson.get('text', '')}",
                    targets=[lesson.get("label")] if lesson.get("label") else [],
                )

    return out


def _fence(text: str) -> str:
    longest = max((len(m.group(0)) for m in re.finditer(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}text\n{text}\n{fence}"


def changes_to_markdown(changes: list[dict[str, Any]]) -> str:
    if not changes:
        return "# 变更记录\n\n本次运行没有检测到修改。\n"
    lines = ["# 变更记录", ""]
    for change in changes:
        lines += [f"## {change['title']}", "", f"- 类型：`{change['kind']}`", f"- 摘要：{change['summary']}"]
        if change.get("reason"):
            lines.append(f"- 原因：{change['reason']}")
        if change.get("targets"):
            lines.append(f"- 关联：{', '.join(change['targets'])}")
        if change.get("before"):
            lines += ["", "### 修改前", "", _fence(change["before"])]
        if change.get("after"):
            lines += ["", "### 修改后", "", _fence(change["after"])]
        lines.append("")
    return "\n".join(lines) + "\n"
