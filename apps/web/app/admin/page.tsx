import type { Metadata } from "next";
import Link from "next/link";
import BrandMark from "../brand-mark";
import ReviewDesk from "./review-desk";
import "./review.css";

export const metadata: Metadata = {
  title: "审核后台 · 星历",
  robots: { index: false, follow: false },
};

export default function AdminPage() {
  return <div className="admin-surface">
    <header className="admin-topbar">
      <div className="admin-topbar-inner">
        <Link className="admin-brand" href="/">
          <BrandMark size={30} />
          <span className="admin-brand-name">星历</span>
          <span className="admin-badge">审核后台</span>
        </Link>
        <Link className="admin-back" href="/">返回日程 ↗</Link>
      </div>
    </header>
    <main className="review-desk">
      <ReviewDesk />
    </main>
  </div>;
}
