import Link from "next/link";
import BrandMark from "./brand-mark";
import Calendar from "./calendar";
import "./calendar-design.css";

export const dynamic = "force-dynamic";

export default function Page() {
  const now = new Date();
  const shanghaiDay = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Shanghai" }).format(now);
  const shanghaiTime = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Shanghai", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  }).format(now);
  const dateLabel = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai", month: "long", day: "numeric",
  }).format(now);
  const weekday = new Intl.DateTimeFormat("zh-CN", { timeZone: "Asia/Shanghai", weekday: "short" }).format(now);
  return <div className="public-calendar">
    <header className="site-bar">
      <div className="site-width site-bar-inner">
        <Link className="site-brand" href="/" aria-label="星历 · 国服二游日历首页">
          <BrandMark size={32} />
          <span className="site-brand-text">
            <h1>星历</h1>
            <span className="site-brand-sub">国服二游日历</span>
          </span>
        </Link>
        <div className="site-bar-right">
          <time className="site-today" dateTime={shanghaiDay} title="北京时间">
            <i className="site-today-dot" aria-hidden="true" />
            <span>{dateLabel} {weekday}</span>
          </time>
          <nav className="site-nav" aria-label="站点导航">
            <a href="#calendar" aria-current="page">日程</a>
            <Link href="/admin">审核后台</Link>
          </nav>
        </div>
      </div>
    </header>
    <main className="site-width site-main">
      <Calendar initialDate={shanghaiDay} initialTime={shanghaiTime} />
    </main>
  </div>;
}
