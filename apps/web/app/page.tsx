import Calendar from "./calendar";

export const dynamic = "force-dynamic";

export default function Page() {
  const shanghaiDay = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Shanghai" }).format(new Date());
  return <main>
    <header>
      <h1>国服二游日历</h1>
      <p>新游开服、版本更新与限时活动</p>
    </header>
    <Calendar initialDate={shanghaiDay} />
  </main>;
}
