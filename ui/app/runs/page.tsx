"use client";
import { Loading, PageHeader, VerdictBadge, useApi } from "@/components/ui";
import type { Page, RunSummary } from "@/lib/api";
import { when } from "@/lib/format";

export default function RunsPage() {
  const state = useApi<Page<RunSummary>>("/api/runs?limit=500");
  return (
    <>
      <PageHeader
        eyebrow={<>Measurements <span className="sep">/</span> runs</>}
        title="Runs"
        lead="Every time a version answered the whole suite. Verdict is from the latest comparison where this run was the new version."
      />
      <Loading state={state}>
        {(page) =>
          page.items.length === 0 ? (
            <p className="empty">No runs yet. Start with <code>mensura run --suite … --target …</code>.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead><tr><th>Version</th><th>Suite</th><th>Status</th><th className="num">Errors</th><th className="num">Cost</th><th>Verdict</th><th className="num">Started</th></tr></thead>
                <tbody>
                  {page.items.map((r) => (
                    <tr key={r.run_id}>
                      <td><code>{r.target_name}@{r.target_version}</code><div className="sub">{r.run_id}</div></td>
                      <td className="mono">{r.suite_name}</td>
                      <td className="mono">{r.status}</td>
                      <td className={`num ${r.error_count ? "worse" : ""}`}>{r.error_count}</td>
                      <td className="num">{r.cost_usd == null ? "not reported" : `$${r.cost_usd.toFixed(4)}`}</td>
                      <td><VerdictBadge verdict={r.verdict} /></td>
                      <td className="when num">{when(r.started_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        }
      </Loading>
    </>
  );
}
