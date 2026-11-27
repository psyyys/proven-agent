import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Archive,
  Database,
  Download,
  FileDiff,
  FileText,
  FolderTree,
  MessageSquare,
  RefreshCw,
  ScrollText,
} from "lucide-react";
import { api } from "../../lib/api";
import type { BundleFile, BundleManifest } from "../../lib/types";
import { useStore } from "../../app/store";
import { Badge, Button, Card, cx, Empty, Spinner } from "../../ui/kit";

const CATEGORY = {
  inputs: { label: "输入", description: "原始数据与上传文档", icon: Database, tone: "accent" as const },
  context: { label: "沟通与上下文", description: "对话、计划与分析员交接", icon: MessageSquare, tone: "accent" as const },
  changes: { label: "修改记录", description: "计划、结论、报告的变更前后", icon: FileDiff, tone: "warn" as const },
  artifacts: { label: "产物", description: "报告、Notebook 与可复现结果", icon: FileText, tone: "ok" as const },
  logs: { label: "日志", description: "运行日志与完整事件流", icon: ScrollText, tone: "neutral" as const },
};

const KIND_ICON: Record<string, typeof FileText> = {
  data: Database,
  document: FileText,
  context: MessageSquare,
  changes: FileDiff,
  report: FileText,
  notebook: Archive,
  log: ScrollText,
  text: FileText,
};

function bytes(n: number) {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

function FileRow({ file }: { file: BundleFile }) {
  const Icon = KIND_ICON[file.kind] ?? FileText;
  return (
    <div className="flex items-center gap-3 border-b border-line px-4 py-2.5 last:border-0">
      <Icon size={15} className="shrink-0 text-muted" />
      <div className="min-w-0 flex-1">
        <div className="truncate font-mono text-[0.82rem] text-ink" title={file.path}>{file.path}</div>
        {file.run_id && <div className="mt-0.5 font-mono text-[0.68rem] text-faint">run {file.run_id}</div>}
      </div>
      <span className="shrink-0 text-xs tabular-nums text-faint">{bytes(file.size)}</span>
    </div>
  );
}

export function FilesView() {
  const { session } = useStore();
  const [manifest, setManifest] = useState<BundleManifest | null>(null);
  const [error, setError] = useState("");
  const requestRef = useRef(0);

  const load = useCallback(() => {
    const request = ++requestRef.current;
    if (!session) {
      setManifest(null);
      return;
    }
    setManifest(null);
    setError("");
    api.files(session.id).then((rows) => {
      if (request === requestRef.current) setManifest(rows);
    }).catch((e) => {
      if (request === requestRef.current) setError(e instanceof Error ? e.message : String(e));
    });
  }, [session]);

  useEffect(() => {
    load();
    return () => {
      requestRef.current += 1;
    };
  }, [load]);

  const totals = useMemo(() => {
    if (!manifest) return [];
    return Object.entries(manifest.categories).map(([key, files]) => {
      const meta = CATEGORY[key as BundleFile["category"]];
      return { key, ...meta, files, size: files.reduce((sum, file) => sum + file.size, 0) };
    });
  }, [manifest]);

  if (!session) return <Empty icon={<FolderTree size={26} />} title="正在准备会话">会话就绪后，这里会显示项目文件和交付包。</Empty>;
  if (error) return <Empty icon={<FolderTree size={26} />} title="项目文件读取失败">{error}</Empty>;
  if (!manifest) return <Spinner label="整理项目文件…" />;

  return (
    <div className="h-full overflow-y-auto p-4 scroll-thin sm:p-6">
      <div className="mx-auto max-w-6xl space-y-5">
        <header className="flex flex-wrap items-start gap-4">
          <div className="min-w-0 flex-1">
            <div className="mb-1 flex items-center gap-2 text-sm text-accent"><FolderTree size={16} /> 交付包</div>
            <h1 className="text-2xl font-semibold tracking-tight">项目文件</h1>
            <p className="mt-1.5 max-w-2xl text-sm leading-relaxed text-muted">
              把这次会话的输入、沟通、修改、产物和日志放在一个可审查的目录里。文件由真实会话与事件日志生成，不是手工整理的截图。
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Button size="sm" variant="ghost" icon={<RefreshCw size={14} />} onClick={load}>刷新</Button>
            <a href={api.bundleUrl(session.id)} className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-accent px-3.5 text-sm font-medium text-on-accent hover:opacity-90">
              <Download size={15} /> 导出交付包
            </a>
          </div>
        </header>

        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <Card>
            <div className="text-xs text-faint">文件总数</div>
            <div className="mt-1 text-2xl font-semibold tabular-nums">{manifest.total_files}</div>
          </Card>
          <Card>
            <div className="text-xs text-faint">交付包大小</div>
            <div className="mt-1 text-2xl font-semibold tabular-nums">{bytes(manifest.total_bytes)}</div>
          </Card>
          <Card>
            <div className="text-xs text-faint">运行次数</div>
            <div className="mt-1 text-2xl font-semibold tabular-nums">{manifest.session.runs.length}</div>
          </Card>
          <Card>
            <div className="text-xs text-faint">生成时间</div>
            <div className="mt-1 text-sm font-medium">{manifest.generated_at}</div>
          </Card>
        </div>

        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
          {totals.map((category) => {
            const Icon = category.icon;
            return (
              <Card key={category.key} className="h-full">
                <div className="flex items-center gap-2">
                  <span className={cx("flex h-8 w-8 items-center justify-center rounded-lg", category.tone === "warn" ? "bg-warn-soft text-warn" : category.tone === "ok" ? "bg-ok-soft text-ok" : category.tone === "neutral" ? "bg-sunken text-muted" : "bg-accent-soft text-accent")}>
                    <Icon size={16} />
                  </span>
                  <div>
                    <div className="text-sm font-semibold">{category.label}</div>
                    <div className="text-[0.7rem] text-faint">{category.files.length} 个文件</div>
                  </div>
                </div>
                <p className="mt-2 text-xs leading-relaxed text-muted">{category.description}</p>
              </Card>
            );
          })}
        </div>

        <div className="space-y-4">
          {totals.map((category) => {
            const Icon = category.icon;
            return (
              <Card key={category.key} bodyClassName="p-0" className="overflow-hidden">
                <header className="flex items-center gap-2 border-b border-line px-4 py-3">
                  <Icon size={16} className="text-muted" />
                  <h2 className="text-sm font-semibold">{category.label}</h2>
                  <Badge tone="neutral">{category.files.length}</Badge>
                  <span className="ml-auto text-xs tabular-nums text-faint">{bytes(category.size)}</span>
                </header>
                {category.files.length ? (
                  <div>{category.files.map((file) => <FileRow key={file.path} file={file} />)}</div>
                ) : (
                  <div className="px-4 py-5 text-xs text-faint">这一类暂时没有文件。</div>
                )}
              </Card>
            );
          })}
        </div>
      </div>
    </div>
  );
}
