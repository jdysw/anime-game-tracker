import { dateRange } from "../../date-range";
import Link from "next/link";
import { gamePath, readEvent } from "../../public-data";

type Props = { params: Promise<{ id: string }> };
export const dynamic = "force-dynamic";

export async function generateMetadata({ params }: Props) {
  const { id } = await params;
  const item = await readEvent(id);
  const title = item.game + " · " + item.title;
  return { title: title + " | 星历", description: item.starts_on + " " + title,
    alternates: { canonical: "/events/" + id }, openGraph: { title, url: "/events/" + id } };
}

export default async function EventPage({ params }: Props) {
  const item = await readEvent((await params).id);
  return (
    <main className="mx-auto max-w-2xl space-y-5 p-6">
      <Link href={gamePath(item.game)}>← {item.game}</Link>
      <article className="space-y-5 rounded-2xl border bg-card p-6">
        <h1 className="text-2xl font-bold">{item.title}</h1>
        <p>{dateRange(item)}（北京时间）</p>
        {item.evidence.excerpt && <blockquote className="whitespace-pre-line border-l-2 pl-4 text-muted-foreground">{item.evidence.excerpt}</blockquote>}
        {/^https?:\/\//i.test(item.evidence.url) && <a className="text-primary underline" href={item.evidence.url} rel="noreferrer">查看来源 · {item.evidence.title}</a>}
      </article>
      <Link href="/">星历首页</Link>
    </main>
  );
}
