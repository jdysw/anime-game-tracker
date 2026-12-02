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
  const weekday = new Intl.DateTimeFormat("zh-CN", { timeZone: "Asia/Shanghai", weekday: "long" }).format(now);
  return <div className="public-calendar">
    <header className="site-bar">
      <div className="site-width site-bar-inner">
        <a className="site-brand" href="/" aria-label="国服二游日历首页">
          <span className="site-mark" aria-hidden="true"><i /><i /><i /><i /></span>
          <span>二游日历</span>
        </a>
        <nav aria-label="站点导航">
          <a href="#calendar" aria-current="page">日历</a>
          <a href="/admin">审核后台</a>
        </nav>
      </div>
    </header>
    <main className="site-width site-main">
      <header className="calendar-intro">
        <div>
          <h1>国服二游日历<span aria-hidden="true">.</span></h1>
          <p>查看开服、版本更新与限时活动。</p>
        </div>
        <div className="today-date">
          <span>{weekday} · 北京时间</span>
          <time dateTime={shanghaiDay}>{dateLabel}</time>
        </div>
      </header>
      <Calendar initialDate={shanghaiDay} initialTime={shanghaiTime} />
    </main>
  </div>;
}
