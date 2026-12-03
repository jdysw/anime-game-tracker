const statuses = {
  running: "采集中", retrying: "等待重试", failed: "已失败",
  succeeded: "已完成", skipped: "跳过重复运行", interrupted: "运行中断",
};
const triggers = { manual: "手动", queued: "手动入队", scheduled: "定时" };
const formatter = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai", dateStyle: "medium", timeStyle: "short",
});

type LaunchLead = { game_id: string; name: string; hint: string; url: string };

type Run = {
  id: number; source_key: string; trigger: keyof typeof triggers; attempt: number;
  status: keyof typeof statuses; started_at: string; finished_at: string | null;
  error_message: string | null;
  counts: { announcements: number; events: number; rejected: number; launch_leads?: LaunchLead[] } | null;
};
export type CollectionStatus = { runs: Run[]; alerts: Run[]; launch_discovery?: Run | null };

function sourceLabel(key: string) {
  return ({
    "arknights-cn": "明日方舟国服官网",
    "endfield-cn": "终末地国服官网",
    "launch-discovery-cn": "好游快爆新游时间表",
    "silverpalace-cn-launch": "白银之城官方微博",
  } as Record<string, string>)[key] ?? key;
}

export default function CollectionMonitor({ status, error, refresh }: {
  status: CollectionStatus | null; error: boolean; refresh: () => void;
}) {
  const leads = status?.launch_discovery?.counts?.launch_leads;
  return <section className="collection-monitor" aria-label="采集运行与告警">
    <div className="collection-heading">
      <h2>采集运行</h2>
      <button type="button" className="secondary" onClick={refresh}>刷新记录</button>
    </div>
    {error && <p role="status">采集记录暂时无法刷新。</p>}
    {!status && !error && <p role="status">正在加载采集记录…</p>}
    {status && <>
      {status.alerts.length > 0 && <section className="collection-alerts" aria-label="未恢复的告警">
        <h3>未恢复的告警</h3>
        <ul>{status.alerts.map(run => <li key={run.id}>
          <strong>{sourceLabel(run.source_key)}</strong>
          <span>{run.error_message} · {formatter.format(new Date(run.finished_at ?? run.started_at))}</span>
        </li>)}</ul>
      </section>}
      {leads && <details>
        <summary>最新新游线索（{leads.length} 条）</summary>
        {leads.length > 0 ? <ul>{leads.map(lead => <li key={lead.game_id}>
          <a href={lead.url} target="_blank" rel="noreferrer">{lead.name}</a> · {lead.hint}
        </li>)}</ul> : <p>本轮暂无新游线索。</p>}
      </details>}
      {status.runs.length === 0 ? <p>暂无采集记录。</p> :
        <div className="collection-table" tabIndex={0} role="region" aria-label="最近采集记录">
          <table>
            <thead><tr><th>来源</th><th>开始（北京时间）</th><th>触发</th><th>结果</th><th>详情</th></tr></thead>
            <tbody>{status.runs.map(run => <tr key={run.id}>
              <td>{sourceLabel(run.source_key)}</td>
              <td><time dateTime={run.started_at}>{formatter.format(new Date(run.started_at))}</time></td>
              <td>{triggers[run.trigger]} · 第 {run.attempt} 次</td>
              <td>{statuses[run.status]}</td>
              <td>{run.error_message || (run.counts?.launch_leads
                ? "新游线索 " + run.counts.launch_leads.length
                : run.counts
                  ? "公告 " + run.counts.announcements + " · 日程 " + run.counts.events + " · 拒收 " + run.counts.rejected
                  : "—")}</td>
            </tr>)}</tbody>
          </table>
        </div>}
    </>}
  </section>;
}
