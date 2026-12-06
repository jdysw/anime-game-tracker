import Link from "next/link";
import BrandMark from "./brand-mark";
import Calendar from "./calendar";
import "./fullcalendar-overrides.css";

export const dynamic = "force-dynamic";

export default function Page() {
  const now = new Date();
  const shanghaiDay = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Shanghai" }).format(now);
  const shanghaiTime = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Shanghai",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).format(now);
  const dateLabel = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    month: "long",
    day: "numeric",
  }).format(now);
  const weekday = new Intl.DateTimeFormat("zh-CN", { timeZone: "Asia/Shanghai", weekday: "short" }).format(now);

  return (
    <div className="public-calendar min-h-screen bg-background text-foreground">
      <header className="sticky top-0 z-30 border-b border-border/85 bg-card/90 backdrop-blur-md">
        <div className="mx-auto flex min-h-[58px] w-full max-w-[1120px] items-center justify-between gap-4 px-4 sm:px-8">
          <Link
            href="/"
            aria-label="星历 · 国服二游日历首页"
            className="inline-flex items-center gap-2.5 text-foreground no-underline"
          >
            <BrandMark
              size={32}
              className="shrink-0 rounded-[9px] shadow-[0_4px_10px_-4px_rgba(27,67,53,0.45)]"
            />
            <span className="inline-flex items-baseline gap-2">
              <h1 className="text-[18px] leading-none font-extrabold tracking-tight text-foreground">星历</h1>
              <span className="hidden border-l border-border pl-2 text-xs font-medium text-muted-foreground sm:inline">
                国服二游日历
              </span>
            </span>
          </Link>

          <div className="flex items-center gap-2 sm:gap-3">
            <time
              dateTime={shanghaiDay}
              title="北京时间"
              className="hidden items-center gap-1.5 rounded-full border border-border bg-[#f3f7f1] px-2.5 py-1 text-xs font-medium whitespace-nowrap text-muted-foreground tabular-nums sm:inline-flex"
            >
              <i
                className="inline-block size-1.5 rounded-full bg-[#3a8b68] shadow-[0_0_0_3px_rgba(58,139,104,0.16)]"
                aria-hidden="true"
              />
              <span>
                {dateLabel} {weekday}
              </span>
            </time>

            <nav
              aria-label="站点导航"
              className="inline-flex items-center gap-0.5 rounded-full border border-border bg-[#eef3ec] p-[3px]"
            >
              <a
                href="#calendar"
                aria-current="page"
                className="rounded-full bg-card px-2.5 py-1 text-xs font-bold text-primary no-underline shadow-xs sm:px-3 sm:text-[13px]"
              >
                主页
              </a>
              <Link
                href="/admin"
                className="rounded-full px-2.5 py-1 text-xs font-medium text-muted-foreground no-underline transition hover:bg-white/65 hover:text-foreground sm:px-3 sm:text-[13px]"
              >
                后台
              </Link>
            </nav>
          </div>
        </div>
      </header>

      <main className="mx-auto w-full max-w-[1120px] px-4 py-5 pb-14 sm:px-8">
        <Calendar initialDate={shanghaiDay} initialTime={shanghaiTime} />
      </main>
    </div>
  );
}
