import Link from "next/link";
import { gameEvents, gameName } from "../../public-data";

type Props = { params: Promise<{ slug: string }> };
export const dynamic = "force-dynamic";

export async function generateMetadata({ params }: Props) {
  const { slug } = await params;
  const name = gameName(slug);
  return { title: name + "国服日历 · 星历", description: name + "近期卡池、版本、前瞻与活动时间。", alternates: { canonical: "/games/" + slug } };
}

export default async function GamePage({ params }: Props) {
  const name = gameName((await params).slug);
  const rows = await gameEvents(name);
  return (
    <main className="mx-auto max-w-3xl space-y-5 p-6">
      <Link href="/games">← 游戏目录</Link>
      <h1 className="text-2xl font-bold">{name} · 国服日历</h1>
      <p className="text-sm text-muted-foreground">进行中及未来 100 天 · 北京时间</p>
      {!rows.length && <p>暂无已发布的日程。</p>}
      <ul className="divide-y">
        {rows.map(item => (
          <li key={item.id}><Link prefetch={false} href={"/events/" + item.id} className="block space-y-1 py-4 hover:text-primary">
            <time className="text-sm text-muted-foreground">{item.starts_on}</time>
            <p className="font-semibold">{item.title}</p>
          </Link></li>
        ))}
      </ul>
      <Link className="inline-block text-primary" href={{ pathname: "/", query: { games: name } }}>在日历中查看更多 →</Link>
    </main>
  );
}
