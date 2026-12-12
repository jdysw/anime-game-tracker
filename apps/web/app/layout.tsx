import type { Metadata } from "next";
import { Toaster } from "@/components/ui/sonner";
import "./globals.css";

export const metadata: Metadata = {
  metadataBase: new URL(process.env.TRACKER_SITE_URL || "https://games.zhixia.uk"),
  title: "星历 · 国服二游日历",
  description: "追踪国服二游的新游开服、版本、前瞻直播、卡池排期与限时活动。",
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>
        {children}
        <Toaster position="top-right" richColors />
        <script
          defer
          src="https://stats.zhixia.uk/script.js"
          data-website-id="131001d5-8725-4e17-a707-4a6dd9a5f38c"
        />
      </body>
    </html>
  );
}
