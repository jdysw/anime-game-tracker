import Calendar from "./calendar";
import "./calendar-design.css";

export const dynamic = "force-dynamic";

export default function Page() {
  const now = new Date();
  const shanghaiDay = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Shanghai" }).format(now);
  const shanghaiTime = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Shanghai", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  }).format(now);
  const shanghaiYear = new Intl.DateTimeFormat("zh-CN", { timeZone: "Asia/Shanghai", year: "numeric" }).format(now);
  const shanghaiMonth = new Intl.DateTimeFormat("zh-CN", { timeZone: "Asia/Shanghai", month: "short" }).format(now);
  const shanghaiDateNum = new Intl.DateTimeFormat("en-US", { timeZone: "Asia/Shanghai", day: "numeric" }).format(now);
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
        <div className="calendar-intro-copy">
          <div className="calendar-intro-title">
            <h1>国服二游日历</h1>
            <span className="calendar-intro-badge">实时同步</span>
          </div>
          <p>一站式追踪新游开服、版本更新、前瞻直播与限时活动。</p>
        </div>
        <time className="today-date" dateTime={shanghaiDay} aria-label={`今天是 ${shanghaiYear}${shanghaiMonth}${shanghaiDateNum}日 ${weekday}`}>
          <span className="today-cal-leaf" aria-hidden="true">
            <span className="today-cal-month">{shanghaiMonth}</span>
            <span className="today-cal-day">{shanghaiDateNum}</span>
          </span>
          <span className="today-cal-meta">
            <strong>{weekday}</strong>
            <span>{shanghaiYear} · 北京时间</span>
          </span>
        </time>
      </header>
      <Calendar initialDate={shanghaiDay} initialTime={shanghaiTime} />
    </main>
  </div>;
}
