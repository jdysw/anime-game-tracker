"use client";

import type { ReactNode } from "react";
import { ExternalLink } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import { labels } from "./calendar-filters";
import type { Kind } from "./calendar-filters";
import { KIND_BADGE_STYLES } from "./calendar-types";
import type { PoolType } from "./calendar-types";

export const CAPSULE_PILL_BASE = "rounded-full px-2 py-0.5 text-[10px] leading-tight font-semibold";

export type StatusTone = "ok" | "info" | "warn" | "danger" | "muted";

export const STATUS_TONE_STYLES: Record<StatusTone, string> = {
  ok: "border-[#c4dfc7] bg-[var(--status-ok-bg)] text-[var(--status-ok-fg)]",
  info: "border-[#b7d6e9] bg-[var(--kind-banner-bg)] text-[var(--kind-banner-fg)]",
  warn: "border-[#e6cfa3] bg-[var(--status-warn-bg)] text-[var(--status-warn-fg)]",
  danger: "border-[#ecc7bf] bg-[var(--status-danger-bg)] text-[var(--status-danger-fg)]",
  muted: "border-border bg-muted text-muted-foreground",
};

export const STATUS_BORDER_STYLES: Record<StatusTone, string> = {
  ok: "border-l-primary",
  info: "border-l-[#3b768c]",
  warn: "border-l-[var(--status-warn-fg)]",
  danger: "border-l-[var(--status-danger-fg)]",
  muted: "border-l-muted-foreground/50",
};

export function StatusPill({
  tone,
  children,
  className,
}: {
  tone: StatusTone;
  children: ReactNode;
  className?: string;
}) {
  return (
    <Badge variant="outline" className={cn("font-semibold", STATUS_TONE_STYLES[tone], className)}>
      {children}
    </Badge>
  );
}

export function KindPill({
  kind,
  label,
  className,
}: {
  kind: Kind;
  label?: string;
  className?: string;
}) {
  return (
    <Badge
      variant="outline"
      className={cn(CAPSULE_PILL_BASE, "font-bold", KIND_BADGE_STYLES[kind], className)}
    >
      {label ?? labels[kind]}
    </Badge>
  );
}

export const POOL_BADGE_STYLES: Record<PoolType, { label: string; className: string }> = {
  role: {
    label: "角色池",
    className: "border-[var(--pool-role-border)] bg-[var(--pool-role-bg)] text-[var(--pool-role-fg)]",
  },
  weapon: {
    label: "武器池",
    className: "border-[var(--pool-weapon-border)] bg-[var(--pool-weapon-bg)] text-[var(--pool-weapon-fg)]",
  },
  chronicled: {
    label: "集录池",
    className: "border-[var(--pool-chronicled-border)] bg-[var(--pool-chronicled-bg)] text-[var(--pool-chronicled-fg)]",
  },
};

export function PoolPill({ poolType, className }: { poolType: PoolType; className?: string }) {
  const meta = POOL_BADGE_STYLES[poolType];
  return (
    <Badge variant="outline" className={cn(CAPSULE_PILL_BASE, meta.className, className)}>
      {meta.label}
    </Badge>
  );
}

export function phaseToneStyle(phase: string): string {
  if (/上半|第一期/.test(phase)) {
    return "border-[var(--phase-first-border)] bg-[var(--phase-first-bg)] text-[var(--phase-first-fg)]";
  }
  if (/下半|第二期/.test(phase)) {
    return "border-[var(--phase-second-border)] bg-[var(--phase-second-bg)] text-[var(--phase-second-fg)]";
  }
  return "border-[var(--phase-full-border)] bg-[var(--phase-full-bg)] text-[var(--phase-full-fg)]";
}

export function PhasePill({
  phase,
  title,
  className,
}: {
  phase: string;
  title?: string;
  className?: string;
}) {
  return (
    <Badge
      variant="outline"
      title={title}
      className={cn(CAPSULE_PILL_BASE, phaseToneStyle(phase), className)}
    >
      {phase}
    </Badge>
  );
}

export function PreviewStatusPill({
  status,
  className,
}: {
  status: "forecast" | "official_preview";
  className?: string;
}) {
  return (
    <Badge
      variant="outline"
      className={cn(
        CAPSULE_PILL_BASE,
        status === "forecast"
          ? "border-[var(--preview-forecast-border)] bg-[var(--preview-forecast-bg)] text-[var(--preview-forecast-fg)]"
          : "border-[var(--preview-official-border)] bg-[var(--preview-official-bg)] text-[var(--preview-official-fg)]",
        className,
      )}
    >
      {status === "forecast" ? "预测" : "官方预告"}
    </Badge>
  );
}

export function ExternalLinkButton({
  href,
  title,
  ariaLabel,
  className,
}: {
  href: string;
  title: string;
  ariaLabel?: string;
  className?: string;
}) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      title={title}
      aria-label={ariaLabel ?? title}
      className={cn(
        "inline-flex size-8 shrink-0 items-center justify-center rounded-lg text-muted-foreground transition hover:bg-secondary hover:text-primary",
        className,
      )}
    >
      <ExternalLink className="size-3.5" />
    </a>
  );
}
