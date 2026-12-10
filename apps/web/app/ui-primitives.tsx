"use client";

import type { ReactNode } from "react";
import { ExternalLink } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import { labels } from "./calendar-filters";
import type { Kind } from "./calendar-filters";
import { KIND_BADGE_STYLES } from "./calendar-types";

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
      className={cn("rounded px-1.5 py-0 text-[10px] font-bold", KIND_BADGE_STYLES[kind], className)}
    >
      {label ?? labels[kind]}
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
