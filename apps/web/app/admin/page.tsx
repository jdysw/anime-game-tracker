import type { Metadata } from "next";
import ReviewDesk from "./review-desk";
import "./review.css";

export const metadata: Metadata = {
  title: "公告审核 · 国服二游日历",
  robots: { index: false, follow: false },
};

export default function AdminPage() {
  return <main className="review-desk">
    <header>
      <a href="/">国服二游日历</a>
      <h1>公告审核</h1>
    </header>
    <ReviewDesk />
  </main>;
}
