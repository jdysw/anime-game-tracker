import Link from "next/link";
import { games } from "../public-data";

export const metadata = { title: "游戏目录 · 星历", alternates: { canonical: "/games" } };

export default function GameIndex() {
  return (
    <main className="mx-auto max-w-3xl space-y-6 p-6">
      <Link href="/">← 星历首页</Link>
      <h1 className="text-2xl font-bold">游戏日历</h1>
      <ul className="grid gap-3 sm:grid-cols-2">
        {Object.entries(games).map(([slug, name]) => (
          <li key={slug}><Link prefetch={false} className="block rounded-xl border bg-card p-4 hover:text-primary" href={"/games/" + slug}>{name}</Link></li>
        ))}
      </ul>
    </main>
  );
}
