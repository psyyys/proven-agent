import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Download, FileDiff, History, Link2, ListChecks, RefreshCw, ShieldCheck } from "lucide-react";
import { api } from "../../lib/api";
import type { ChangeRecord } from "../../lib/types";
import { Badge, Card, cx, Empty, IconButton, Spinner } from "../../ui/kit";

const KIND: Record<ChangeRecord["kind"], { label: string; tone: "accent" | "ok" | "warn"; icon: typeof FileDiff; cls: string }> = {
  plan_edit: { label: "计划修改", tone: "accent", icon: ListChecks, cls: "bg-accent-soft text-accent" },
  finding_replace: { label: "结论更正", tone: "warn", icon: FileDiff, cls: "bg-warn-soft text-warn" },
  report_rewrite: { label: "报告重写", tone: "warn", icon: FileDiff, cls: "bg-warn-soft text-warn" },
  lesson_add: { label: "经验新增", tone: "ok", icon: History, cls: "bg-ok-soft text-ok" },
};

function timeLabel(ts: number) {
  return new Date(ts * 1000).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function DiffBlock({ label, text }: { label: string; text: string }) {
  if (!text) return null;
  return (
    <details className="group rounded-lg border border-line bg-sunken/50">
      <summary className="flex cursor-pointer list-none items-center gap-2 px-3 py-2 text-xs font-medium text-muted">
        <span>{label}</span>
        <span className="ml-auto text-faint group-open:hidden">展开</span>
        <span className="ml-auto hidden text-faint group-open:inline">收起</span>
      </summary>
      <pre className="max-h-80 overflow-auto whitespace-pre-wrap break-words border-t border-line px-3 py-2.5 font-mono text-xs leading-relaxed text-ink scroll-thin">
        {text}
      </pre>
    </details>
  );
}

export function ChangesPanel({ runId, onFocus, onCount }: { runId: string | null; onFocus: (id: string) => void; onCount: (n: number) => void }) {
  const [items, setItems] = useState<ChangeRecord[] | null>(null);
  const [error, setError] = useState("");
  const requestRef = useRef(0);

  const load = useCallback((background = false) => {
    const request = ++requestRef.current;
    if (!runId) {
      setItems(null);
      return;
    }
    if (!background) setItems(null);
    setError("");
    api.changes(runId).then((rows) => {
      if (request !== requestRef.current) return;
      setItems(rows);
      onCount(rows.length);
    }).catch((e) => {
      if (request !== requestRef.current) return;
      setError(e instanceof Error ? e.message : String(e));
    });
  }, [runId, onCount]);

  useEffect(() => {
    load();
    const timer = window.setInterval(() => load(true), 5000);
    return () => {
      requestRef.current += 1;
      window.clearInterval(timer);
    };
  }, [load]);

  const groups = useMemo(() => {
    const map = new Map<ChangeRecord["kind"], ChangeRecord[]>();
    for (const item of items ?? []) (map.get(item.kind) ?? map.set(item.kind, []).get(item.kind)!).push(item);
    return map;
  }, [items]);

  if (!runId) return <Empty icon={<FileDiff size={26} />} title="还没有运行记录">完成一次分析后，这里会显示计划、结论和报告的修改记录。</Empty>;
  if (error) return <Empty icon={<FileDiff size={26} />} title="变更记录读取失败">{error}</Empty>;
  if (!items) return <Spinner label="读取变更记录…" />;
  if (!items.length) return <Empty icon={<ShieldCheck size={26} />} title="本次运行没有修改">如果用户改计划、审核员退回结论或报告重写，记录会出现在这里。</Empty>;

  return (
    <div className="space-y-4">
      <div className="flex items-start gap-3 rounded-xl border border-accent/30 bg-accent-soft/50 p-3.5">
        <FileDiff size={18} className="mt-0.5 shrink-0 text-accent" />
        <div className="min-w-0">
          <div className="text-sm font-semibold">本次运行共 {items.length} 项变更</div>
          <p className="mt-1 text-xs leading-relaxed text-muted">记录来自真实事件日志，可回放旧运行；每项都保留修改原因、前后内容和关联证据。</p>
        </div>
        <div className="ml-auto flex shrink-0 items-center gap-1">
          <IconButton label="刷新变更记录" onClick={() => load()}><RefreshCw size={15} /></IconButton>
          <a href={api.changesUrl(runId)} className="inline-flex h-9 w-9 items-center justify-center rounded-lg text-muted hover:bg-sunken hover:text-ink" title="导出变更记录（Markdown）" aria-label="导出变更记录（Markdown）">
            <Download size={15} />
          </a>
        </div>
      </div>

      {[...groups.entries()].map(([kind, rows]) => {
        const meta = KIND[kind];
        const Icon = meta.icon;
        return (
          <section key={kind} className="space-y-2.5">
            <div className="flex items-center gap-2 px-1">
              <Icon size={15} className="text-muted" />
              <h3 className="text-sm font-semibold">{meta.label}</h3>
              <Badge tone="neutral">{rows.length}</Badge>
            </div>
            {rows.map((item) => (
              <Card key={item.id} className="overflow-hidden">
                <div className="flex items-start gap-3">
                  <span className={cx("mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg", meta.cls)}>
                    <Icon size={16} />
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-semibold">{item.title}</span>
                      <Badge tone={meta.tone}>{item.summary}</Badge>
                      <span className="ml-auto font-mono text-[0.7rem] text-faint">{timeLabel(item.ts)} · #{item.seq}</span>
                    </div>
                    {item.reason && <p className="mt-1.5 whitespace-pre-wrap break-words text-xs leading-relaxed text-muted">{item.reason}</p>}
                    {item.targets.length > 0 && (
                      <div className="mt-2 flex flex-wrap items-center gap-1.5">
                        <Link2 size={12} className="text-faint" />
                        {item.targets.map((target, i) => {
                          const focusId = /^C\d+$/.test(target) ? `cell-${target}` : /^F\d+$/.test(target) ? `finding-${target}` : null;
                          return focusId ? (
                            <button key={`${target}-${i}`} onClick={() => onFocus(focusId)} className="rounded bg-sunken px-1.5 py-0.5 font-mono text-[0.7rem] text-accent hover:bg-accent-soft">
                              {target}
                            </button>
                          ) : (
                            <span key={`${target}-${i}`} className="rounded bg-sunken px-1.5 py-0.5 font-mono text-[0.7rem] text-muted">{target}</span>
                          );
                        })}
                      </div>
                    )}
                  </div>
                </div>
                {(item.before || item.after) && (
                  <div className="mt-3 grid gap-2 lg:grid-cols-2">
                    <DiffBlock label="修改前" text={item.before} />
                    <DiffBlock label="修改后" text={item.after} />
                  </div>
                )}
              </Card>
            ))}
          </section>
        );
      })}
    </div>
  );
}
