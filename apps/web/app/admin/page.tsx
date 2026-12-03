import type { Metadata } from "next";
import ReviewDesk from "./review-desk";
import "./review.css";

export const metadata: Metadata = {
  title: "公告审核 · 国服二游日历",
  robots: { index: false, follow: false },
};

export default function AdminPage() {
  return <div className="admin-surface"><main className="review-desk">
    <header className="admin-header">
      <div>
      <h1>审核后台</h1>
      <p>查看自动审核结果、公告证据和采集运行。</p>
      </div>
      <a href="/">国服二游日历</a>
    </header>
    <ReviewDesk />
  </main></div>;
}
