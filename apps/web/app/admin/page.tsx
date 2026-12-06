import type { Metadata } from "next";
import Link from "next/link";
import { ArrowUpRight } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import BrandMark from "../brand-mark";
import ReviewDesk from "./review-desk";

export const metadata: Metadata = {
  title: "后台 · 星历",
  robots: { index: false, follow: false },
};

export default function AdminPage() {
  return (
    <div
      className="min-h-screen text-foreground"
      style={{
        background:
          "radial-gradient(circle at 18% 0%, rgba(217, 234, 214, 0.52), transparent 46%), radial-gradient(circle at 86% 14%, rgba(220, 231, 100, 0.14), transparent 38%), var(--background)",
      }}
    >
      <header className="sticky top-0 z-30 border-b border-border/85 bg-card/90 backdrop-blur-md">
        <div className="mx-auto flex min-h-[58px] w-full max-w-[1360px] items-center justify-between gap-4 px-4 sm:px-6">
          <Link
            href="/"
            className="inline-flex items-center gap-2.5 text-[17px] font-extrabold tracking-tight text-foreground no-underline"
          >
            <BrandMark
              size={30}
              className="shrink-0 rounded-lg shadow-[0_4px_10px_-4px_rgba(27,67,53,0.45)]"
            />
            <span>星历</span>
            <Badge
              variant="secondary"
              className="border-[#cde0cd] bg-secondary px-2.5 py-0.5 text-[0.74rem] font-semibold text-primary"
            >
              后台
            </Badge>
          </Link>
          <Button
            variant="outline"
            size="sm"
            asChild
            className="rounded-full border-border bg-card text-muted-foreground hover:border-[#b7ccb9] hover:bg-secondary/60 hover:text-primary"
          >
            <Link href="/">
              返回主页
              <ArrowUpRight className="size-3.5" />
            </Link>
          </Button>
        </div>
      </header>
      <main className="mx-auto w-full max-w-[1360px] px-4 py-5 pb-14 sm:px-6">
        <ReviewDesk />
      </main>
    </div>
  );
}
