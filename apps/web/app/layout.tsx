import type { Metadata } from "next";
import "./theme.css";

export const metadata: Metadata = {
  title: "国服二游日历",
  description: "查看国服二游的新游开服、版本更新和限时活动。",
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return <html lang="zh-CN"><body>{children}</body></html>;
}
