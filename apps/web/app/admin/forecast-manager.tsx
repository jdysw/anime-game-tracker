"use client";

import { useState } from "react";
import { ExternalLink, Plus, RefreshCw, Search, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { cn } from "@/lib/utils";
import { manualPreviewTypeMeta, prepareManualPreviewPayload } from "./manual-preview";
import type { ManualPreviewItem, ManualPreviewTypeTone, NewManualPreview } from "./manual-preview";
import { STATUS_BORDER_STYLES, StatusPill } from "../ui-primitives";
import type { StatusTone } from "../ui-primitives";
import gameRegistry from "../game-registry.generated.json";

export type { ManualPreviewItem, NewManualPreview };

export type ForecastCandidate = {
  candidate_key: string;
  source_key: string;
  source_name: string;
  source_url: string;
  tier: string;
  game: string;
  version: string;
  phase: string;
  kind: "banner" | "version";
  raw_slug: string;
  title: string;
  raw_title: string;
  aliases: string[];
  estimated_on: string | null;
  evidence: string;
  observed_at: string;
  status: "pending" | "published" | "approved" | "ignored" | "superseded";
  official?: { title: string; url: string; status: "confirmed" | "official_preview"; event_id: number | null };
  needs_name: boolean;
  reviewer: string | null;
  reviewed_at: string | null;
};

export type ForecastList = {
  pending_count: number;
  items: ForecastCandidate[];
  manual_previews?: ManualPreviewItem[];
  supported_games?: string[];
};

const manualTypeBadgeStyles: Record<ManualPreviewTypeTone, string> = {
  version: "border-[#cfd0e6] bg-[var(--kind-version-bg)] text-[var(--kind-version-fg)]",
  role: "border-[#bdddf2] bg-[var(--kind-banner-bg)] text-[var(--kind-banner-fg)]",
  weapon: "border-[#d9c4a2] bg-[var(--kind-launch-bg)] text-[var(--kind-launch-fg)]",
  warn: "border-[#e6cfa3] bg-[var(--status-warn-bg)] text-[var(--status-warn-fg)]",
};

const DEFAULT_GAMES = gameRegistry.supportedGames;

const statusLabels: Record<ForecastCandidate["status"], string> = {
  pending: "待核名",
  published: "自动上线",
  approved: "已人工通过",
  ignored: "已忽略",
  superseded: "已被官方取代",
};

export default function ForecastManager({
  data,
  error,
  busy,
  refresh,
  onDecide,
  onCreateManual,
  onDeleteManual,
}: {
  data: ForecastList | null;
  error: boolean;
  busy: boolean;
  refresh: () => void;
  onDecide: (
    item: ForecastCandidate,
    status: "approved" | "ignored" | "reset",
    title?: string,
    aliases?: string[],
  ) => Promise<void>;
  onCreateManual: (payload: NewManualPreview) => Promise<void>;
  onDeleteManual: (id: number) => Promise<void>;
}) {
  const [draftTitles, setDraftTitles] = useState<Record<string, string>>({});
  const [draftAliases, setDraftAliases] = useState<Record<string, string>>({});
  const [savingKey, setSavingKey] = useState<string | null>(null);
  const [savedKey, setSavedKey] = useState<string | null>(null);
  const [actionError, setActionError] = useState("");
  const [filter, setFilter] = useState<"all" | "pending" | "live" | "ignored" | "superseded">("all");
  const [query, setQuery] = useState("");
  const [showAdd, setShowAdd] = useState(false);
  const [creating, setCreating] = useState(false);
  const [deletingId, setDeletingId] = useState<number | null>(null);
  const [aliasesText, setAliasesText] = useState("");
  const [manualError, setManualError] = useState("");
  const [form, setForm] = useState<NewManualPreview>({
    game: "白银之城",
    version: "",
    kind: "version",
    phase: "",
    pool: "",
    title: "",
    day: "",
    official: true,
    source: "官方前瞻预告",
    url: "",
  });

  async function submitManual(event: React.FormEvent) {
    event.preventDefault();
    setManualError("");
    setActionError("");
    const prepared = prepareManualPreviewPayload({ ...form, aliasesText });
    if (!prepared.ok) {
      setManualError(prepared.error);
      toast.error(prepared.error);
      return;
    }
    setCreating(true);
    try {
      await onCreateManual(prepared.payload);
      setForm((prev) => ({
        ...prev,
        version: "",
        phase: "",
        pool: "",
        title: "",
        day: "",
        url: "",
      }));
      setAliasesText("");
      setManualError("");
      setShowAdd(false);
      toast.success("已补录预告并实时生效");
    } catch (issue) {
      const msg = issue instanceof Error ? issue.message : "补录失败，请检查输入。";
      setManualError(msg);
      setActionError(msg);
      toast.error(msg);
    } finally {
      setCreating(false);
    }
  }

  async function handleDeleteManual(id: number) {
    setDeletingId(id);
    setActionError("");
    try {
      await onDeleteManual(id);
      toast.success("已删除手动补录");
    } catch (issue) {
      const msg = issue instanceof Error ? issue.message : "删除失败，请重试。";
      setActionError(msg);
      toast.error(msg);
    } finally {
      setDeletingId(null);
    }
  }

  async function submit(item: ForecastCandidate, status: "approved" | "ignored" | "reset") {
    setSavingKey(item.candidate_key);
    setActionError("");
    setSavedKey(null);
    try {
      const title = (draftTitles[item.candidate_key] ?? item.title).trim();
      const aliasRaw = draftAliases[item.candidate_key] ?? item.aliases.join(" / ");
      const aliases = aliasRaw
        .split(/[/／,，、]/)
        .map((s) => s.trim())
        .filter(Boolean);
      await onDecide(item, status, title, aliases);
      setSavedKey(item.candidate_key);
      const toastLabel =
        status === "approved"
          ? "已通过上线"
          : status === "ignored"
            ? "已忽略该候选"
            : "已恢复默认状态";
      toast.success(toastLabel);
    } catch (issue) {
      const msg = issue instanceof Error ? issue.message : "保存失败，请重试。";
      setActionError(msg);
      toast.error(msg);
    } finally {
      setSavingKey(null);
    }
  }

  const allItems = data?.items ?? [];
  const normalized = query.normalize("NFKC").trim().toLowerCase();
  const filtered = allItems.filter((item) => {
    if (filter === "all" && item.status === "superseded") return false;
    if (filter === "superseded" && item.status !== "superseded") return false;
    if (filter === "pending" && item.status !== "pending") return false;
    if (filter === "live" && item.status !== "published" && item.status !== "approved") return false;
    if (filter === "ignored" && item.status !== "ignored") return false;
    if (!normalized) return true;
    const text = `${item.game} ${item.version} ${item.title} ${item.raw_slug} ${item.source_name}`.toLowerCase();
    return text.includes(normalized);
  });

  const liveCount = allItems.filter((item) => item.status === "published" || item.status === "approved").length;
  const ignoredCount = allItems.filter((item) => item.status === "ignored").length;

  const archivedCount = allItems.filter((item) => item.status === "superseded").length;
  const filterPills: { key: typeof filter; label: string; count: number }[] = [
    { key: "all", label: "全部候选", count: allItems.length - archivedCount },
    { key: "pending", label: "待核名", count: data?.pending_count ?? 0 },
    { key: "live", label: "已上线", count: liveCount },
    { key: "ignored", label: "已忽略", count: ignoredCount },
    { key: "superseded", label: "官方归档", count: archivedCount },
  ];

  const gameOptions = data?.supported_games && data.supported_games.length > 0 ? data.supported_games : DEFAULT_GAMES;

  return (
    <Card className="gap-4 py-5 shadow-xs" aria-label="社区预测候选">
      <CardHeader className="flex flex-col gap-3 px-5 sm:flex-row sm:items-start sm:justify-between">
        <div className="space-y-1">
          <CardTitle className="text-lg font-bold tracking-tight">社区预测与官方预告</CardTitle>
          <CardDescription>
            管理自动抓取的社区预测候选，或一键补录官方前瞻版本/卡池预告（实时生效，无需重新发版）。
          </CardDescription>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            size="sm"
            onClick={() => {
              setManualError("");
              setShowAdd(true);
            }}
          >
            <Plus className="size-3.5" />
            补录官方预告
          </Button>
          <Button type="button" variant="outline" size="sm" disabled={busy} onClick={refresh}>
            <RefreshCw className="size-3.5" />
            刷新
          </Button>
        </div>
      </CardHeader>

      <CardContent className="space-y-4 px-5">
        <Dialog
          open={showAdd}
          onOpenChange={(open) => {
            setShowAdd(open);
            setManualError("");
          }}
        >
          <DialogContent className="bg-card sm:max-w-xl">
            <DialogHeader>
              <DialogTitle>补录官方前瞻 / 预测预告</DialogTitle>
              <DialogDescription>提交后将实时同步至公开日历与匹配索引，无需重新构建。</DialogDescription>
            </DialogHeader>
            <form onSubmit={(event) => void submitManual(event)} className="space-y-4">
              <div className="grid gap-3.5 sm:grid-cols-2">
                <div className="space-y-1.5">
                  <span className="text-xs font-semibold text-muted-foreground">游戏</span>
                  <Select
                    value={form.game}
                    onValueChange={(value) => {
                      setManualError("");
                      setForm((prev) => ({ ...prev, game: value }));
                    }}
                  >
                    <SelectTrigger aria-label="游戏" className="w-full bg-background">
                      <SelectValue placeholder="选择游戏" />
                    </SelectTrigger>
                    <SelectContent position="popper">
                      {gameOptions.map((g) => (
                        <SelectItem key={g} value={g}>
                          {g}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>

                <div className="space-y-1.5">
                  <span className="text-xs font-semibold text-muted-foreground">类型</span>
                  <Select
                    value={form.kind}
                    onValueChange={(value) => {
                      const nextKind = value as "version" | "banner";
                      setManualError("");
                      setForm((prev) => ({
                        ...prev,
                        kind: nextKind,
                        phase: nextKind === "banner" ? prev.phase : "",
                        pool: nextKind === "banner" ? (prev.kind === "banner" ? prev.pool : "") : "",
                      }));
                    }}
                  >
                    <SelectTrigger aria-label="预告类型" className="w-full bg-background">
                      <SelectValue placeholder="选择类型" />
                    </SelectTrigger>
                    <SelectContent position="popper">
                      <SelectItem value="version">版本更新</SelectItem>
                      <SelectItem value="banner">卡池预告</SelectItem>
                    </SelectContent>
                  </Select>
                </div>

                <label className="space-y-1.5">
                  <span className="text-xs font-semibold text-muted-foreground">版本号</span>
                  <Input
                    required
                    placeholder="如 1.1"
                    value={form.version}
                    onChange={(e) => {
                      setManualError("");
                      setForm((prev) => ({ ...prev, version: e.target.value }));
                    }}
                    className="bg-background"
                  />
                </label>

                <label className="space-y-1.5">
                  <span className="text-xs font-semibold text-muted-foreground">日期</span>
                  <Input
                    required
                    type="date"
                    value={form.day}
                    onChange={(e) => {
                      setManualError("");
                      setForm((prev) => ({ ...prev, day: e.target.value }));
                    }}
                    className="bg-background"
                  />
                </label>

                {form.kind === "banner" && (
                  <>
                    <div className="space-y-1.5">
                      <span className="text-xs font-semibold text-muted-foreground">卡池类型</span>
                      <Select
                        value={form.pool}
                        onValueChange={(value) => {
                          setManualError("");
                          setForm((prev) => ({ ...prev, pool: value as "role" | "weapon" }));
                        }}
                      >
                        <SelectTrigger
                          aria-label="卡池类型"
                          aria-invalid={Boolean(manualError && !form.pool)}
                          className="w-full bg-background"
                        >
                          <SelectValue placeholder="请选择角色池或武器池" />
                        </SelectTrigger>
                        <SelectContent position="popper">
                          <SelectItem value="role">角色池</SelectItem>
                          <SelectItem value="weapon">武器池</SelectItem>
                        </SelectContent>
                      </Select>
                    </div>

                    <label className="space-y-1.5">
                      <span className="text-xs font-semibold text-muted-foreground">期次</span>
                      <Input
                        placeholder="如 上半 / 第二期"
                        value={form.phase}
                        onChange={(e) => {
                          setManualError("");
                          setForm((prev) => ({ ...prev, phase: e.target.value }));
                        }}
                        className="bg-background"
                      />
                    </label>
                  </>
                )}

                <label className="space-y-1.5 sm:col-span-2">
                  <span className="text-xs font-semibold text-muted-foreground">展示标题</span>
                  <Input
                    required
                    placeholder={
                      form.kind === "version"
                        ? "如 1.1 版本「旧愿与新雪」"
                        : form.pool === "weapon"
                          ? "如 石中流火之谜 · 她心、炉芯（池名或 UP 武器名）"
                          : "如 灰姑娘 · 蝼蚁的复仇（角色名或池名）"
                    }
                    value={form.title}
                    onChange={(e) => {
                      setManualError("");
                      setForm((prev) => ({ ...prev, title: e.target.value }));
                    }}
                    className="bg-background"
                  />
                </label>

                <label className="space-y-1.5 sm:col-span-2">
                  <span className="text-xs font-semibold text-muted-foreground">匹配别名（选填，用 / 分隔）</span>
                  <Input
                    placeholder="留空则按标题自动提取，用于匹配官方公告自动替换"
                    value={aliasesText}
                    onChange={(e) => {
                      setManualError("");
                      setAliasesText(e.target.value);
                    }}
                    className="bg-background"
                  />
                </label>

                <label className="space-y-1.5">
                  <span className="text-xs font-semibold text-muted-foreground">来源名称</span>
                  <Input
                    required
                    value={form.source}
                    onChange={(e) => {
                      setManualError("");
                      setForm((prev) => ({ ...prev, source: e.target.value }));
                    }}
                    className="bg-background"
                  />
                </label>

                <label className="space-y-1.5">
                  <span className="text-xs font-semibold text-muted-foreground">官方来源链接（https）</span>
                  <Input
                    required
                    type="url"
                    placeholder="https://..."
                    value={form.url}
                    onChange={(e) => {
                      setManualError("");
                      setForm((prev) => ({ ...prev, url: e.target.value }));
                    }}
                    className="bg-background"
                  />
                </label>

                <label className="flex cursor-pointer items-center gap-2 text-xs font-medium text-foreground sm:col-span-2">
                  <input
                    type="checkbox"
                    checked={form.official}
                    onChange={(e) => setForm((prev) => ({ ...prev, official: e.target.checked }))}
                    className="size-4 accent-[var(--primary)]"
                  />
                  <span>标记为官方预告（取消勾选则显示为社区预测）</span>
                </label>
              </div>

              {manualError && (
                <p
                  className="rounded-lg border border-[#ecc7bf] bg-[var(--status-danger-bg)] px-3 py-2 text-xs font-medium text-[var(--status-danger-fg)]"
                  role="alert"
                >
                  {manualError}
                </p>
              )}

              <DialogFooter>
                <Button type="button" variant="outline" onClick={() => setShowAdd(false)}>
                  取消
                </Button>
                <Button type="submit" disabled={creating}>
                  {creating ? "保存中…" : "确认上线"}
                </Button>
              </DialogFooter>
            </form>
          </DialogContent>
        </Dialog>

        {data?.manual_previews && data.manual_previews.length > 0 && (
          <div className="space-y-2.5 rounded-xl border border-border bg-muted/35 p-3.5">
            <h3 className="text-xs font-bold tracking-wide text-muted-foreground uppercase">
              已手动补录（{data.manual_previews.length}）
            </h3>
            <ul className="space-y-2">
              {data.manual_previews.map((item) => {
                const typeMeta = manualPreviewTypeMeta(item);
                return (
                  <li
                    key={item.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border bg-card px-3 py-2 text-sm"
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge variant="secondary" className="bg-secondary text-primary">
                        {item.game}
                      </Badge>
                      <Badge variant="outline" className={cn("font-semibold", manualTypeBadgeStyles[typeMeta.tone])}>
                        {typeMeta.label}
                      </Badge>
                      <Badge
                        variant="outline"
                        className={cn(
                          "text-[11px]",
                          item.official
                            ? "border-border bg-secondary text-primary"
                            : "border-[#e6cfa3] bg-[var(--status-warn-bg)] text-[var(--status-warn-fg)]",
                        )}
                      >
                        {item.official ? "官方预告" : "社区预测"}
                      </Badge>
                      <Badge variant="outline" className="font-mono text-[11px]">
                        {item.version}
                        {item.phase ? " · " + item.phase : ""}
                      </Badge>
                      <strong className="font-semibold text-foreground">{item.title}</strong>
                      <span className="text-xs text-muted-foreground tabular-nums">
                        {item.day} · {item.source}
                      </span>
                    </div>
                    <Button
                      type="button"
                      variant="outline"
                      size="xs"
                      disabled={busy || deletingId === item.id}
                      onClick={() => void handleDeleteManual(item.id)}
                      className="text-muted-foreground hover:border-[#ecc7bf] hover:bg-[var(--status-danger-bg)] hover:text-[var(--status-danger-fg)]"
                    >
                      <Trash2 className="size-3" />
                      {deletingId === item.id ? "删除中…" : "删除"}
                    </Button>
                  </li>
                );
              })}
            </ul>
          </div>
        )}

        {actionError && (
          <p
            className="rounded-lg border border-[#ecc7bf] bg-[var(--status-danger-bg)] px-3.5 py-2.5 text-sm font-medium text-[var(--status-danger-fg)]"
            role="alert"
          >
            {actionError}
          </p>
        )}

        {error && (
          <p
            className="rounded-lg border border-[#ecc7bf] bg-[var(--status-danger-bg)] px-3.5 py-2.5 text-sm font-medium text-[var(--status-danger-fg)]"
            role="alert"
          >
            无法加载预测候选列表，请稍后重试。
          </p>
        )}

        {!data ? (
          <p className="py-8 text-center text-sm text-muted-foreground">正在加载预测候选…</p>
        ) : (
          <>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="inline-flex flex-wrap items-center gap-1.5" role="group" aria-label="状态筛选">
                {filterPills.map((pill) => {
                  const active = filter === pill.key;
                  return (
                    <button
                      key={pill.key}
                      type="button"
                      aria-pressed={active}
                      onClick={() => setFilter(pill.key)}
                      className={cn(
                        "inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold transition",
                        active
                          ? "border-primary bg-primary text-primary-foreground"
                          : "border-border bg-card text-muted-foreground hover:border-[#b7ccb9] hover:bg-secondary/60 hover:text-foreground",
                      )}
                    >
                      <span>{pill.label}</span>
                      <span
                        className={cn(
                          "rounded-full px-1.5 text-[11px] tabular-nums",
                          active ? "bg-white/20 text-primary-foreground" : "bg-muted text-muted-foreground",
                        )}
                      >
                        {pill.count}
                      </span>
                    </button>
                  );
                })}
              </div>

              <div className="relative w-full sm:w-64">
                <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted-foreground" />
                <Input
                  type="search"
                  value={query}
                  placeholder="搜索游戏、角色名或标识…"
                  onChange={(event) => setQuery(event.target.value)}
                  className="h-8 bg-card pl-8 text-xs sm:text-sm"
                />
              </div>
            </div>

            {filtered.length === 0 ? (
              <p className="rounded-lg border border-dashed border-border py-8 text-center text-sm text-muted-foreground">
                {normalized || filter !== "all" ? "没有符合条件的预测候选。" : "当前尚无社区预测快照。"}
              </p>
            ) : (
              <div className="space-y-3">
                {filtered.map((item) => {
                  const titleVal = draftTitles[item.candidate_key] ?? item.title;
                  const aliasVal = draftAliases[item.candidate_key] ?? item.aliases.join(" / ");
                  const disabled = busy || savingKey === item.candidate_key;
                  const tone: StatusTone = item.status === "ignored" ? "danger" : item.status === "pending" ? "warn" : "ok";

                  return (
                    <Card
                      key={item.candidate_key}
                      className={cn(
                        "gap-3 border-l-4 py-4 shadow-none transition hover:border-border/80",
                        STATUS_BORDER_STYLES[tone],
                      )}
                    >
                      <CardContent className="space-y-3 px-4">
                        <div className="flex flex-wrap items-start justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-2">
                            <Badge variant="secondary" className="bg-secondary text-primary">
                              {item.game}
                            </Badge>
                            <Badge variant="outline" className="font-mono text-[11px]">
                              {item.version}
                              {item.phase ? " · " + item.phase : ""}
                            </Badge>
                            <h3 className="text-base font-bold text-foreground">{item.title}</h3>
                          </div>
                          <div className="flex items-center gap-2">
                            {savedKey === item.candidate_key && (
                              <StatusPill tone="ok" className="font-medium">
                                已生效
                              </StatusPill>
                            )}
                            <StatusPill tone={tone}>{statusLabels[item.status]}</StatusPill>
                          </div>
                        </div>

                        <dl className="grid gap-x-4 gap-y-2 rounded-lg bg-muted/45 px-3 py-2.5 text-xs sm:grid-cols-2 lg:grid-cols-4">
                          <div>
                            <dt className="text-[11px] font-medium text-muted-foreground">来源</dt>
                            <dd className="mt-0.5 font-medium text-foreground">
                              <a
                                href={item.source_url}
                                target="_blank"
                                rel="noreferrer"
                                className="inline-flex items-center gap-1 text-primary hover:underline"
                              >
                                {item.source_name}（{item.tier}）
                                <ExternalLink className="size-3" />
                              </a>
                            </dd>
                          </div>
                          <div>
                            <dt className="text-[11px] font-medium text-muted-foreground">预计日期</dt>
                            <dd className="mt-0.5 font-medium text-foreground tabular-nums">
                              {item.estimated_on || "按版本日期锚定"}
                            </dd>
                          </div>
                          <div>
                            <dt className="text-[11px] font-medium text-muted-foreground">原始标识</dt>
                            <dd className="mt-0.5">
                              <code className="rounded bg-background px-1.5 py-0.5 text-[11px] text-foreground">
                                {item.raw_slug}
                              </code>
                            </dd>
                          </div>
                          {item.reviewer && (
                            <div>
                              <dt className="text-[11px] font-medium text-muted-foreground">人工处理</dt>
                              <dd className="mt-0.5 font-medium text-foreground">{item.reviewer}</dd>
                            </div>
                          )}
                        </dl>

                        <blockquote className="border-l-2 border-[#b7ccb9] pl-3 text-xs leading-relaxed text-muted-foreground">
                          {item.evidence}
                        </blockquote>

                        {item.official && (
                          <a href={item.official.url} target="_blank" rel="noreferrer" className="text-sm text-primary underline">
                            {item.official.status === "confirmed" ? "正式日程" : "官方预告"} · {item.official.title}
                          </a>
                        )}
                        {item.status !== "superseded" && <div className="grid gap-3 pt-1 sm:grid-cols-2 lg:grid-cols-[1fr_1fr_auto] lg:items-end">
                          <label className="space-y-1">
                            <span className="text-xs font-semibold text-muted-foreground">中文名称</span>
                            <Input
                              type="text"
                              value={titleVal}
                              disabled={disabled}
                              onChange={(event) =>
                                setDraftTitles((prev) => ({ ...prev, [item.candidate_key]: event.target.value }))
                              }
                              className="h-8 bg-background text-sm"
                            />
                          </label>
                          <label className="space-y-1">
                            <span className="text-xs font-semibold text-muted-foreground">匹配别名（用 / 分隔）</span>
                            <Input
                              type="text"
                              value={aliasVal}
                              disabled={disabled}
                              onChange={(event) =>
                                setDraftAliases((prev) => ({ ...prev, [item.candidate_key]: event.target.value }))
                              }
                              className="h-8 bg-background text-sm"
                            />
                          </label>
                          <div className="flex flex-wrap items-center gap-2">
                            <Button
                              type="button"
                              size="sm"
                              disabled={disabled || !titleVal.trim()}
                              onClick={() => void submit(item, "approved")}
                            >
                              {savingKey === item.candidate_key ? "保存中…" : "通过上线"}
                            </Button>
                            <Button
                              type="button"
                              variant="outline"
                              size="sm"
                              disabled={disabled}
                              onClick={() => void submit(item, "ignored")}
                            >
                              忽略
                            </Button>
                            {(item.status === "approved" || item.status === "ignored") && (
                              <Button
                                type="button"
                                variant="ghost"
                                size="sm"
                                disabled={disabled}
                                onClick={() => void submit(item, "reset")}
                              >
                                恢复默认
                              </Button>
                            )}
                          </div>
                        </div>}
                      </CardContent>
                    </Card>
                  );
                })}
              </div>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}
