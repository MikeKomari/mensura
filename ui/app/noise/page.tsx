"use client";
import { Loading, PageHeader, useApi } from "@/components/ui";
import type { NoiseMeasurement } from "@/lib/api";
import { signed, when } from "@/lib/format";

export default function NoisePage() {
  const state = useApi<NoiseMeasurement[]>("/api/noise");
  return (
    <>
      <PageHeader
        eyebrow={<>Measurements <span className="sep">/</span> A/A runs</>}
        title="Noise"
        lead="The same version, run twice, rarely scores exactly the same. Each row shows how far apart two runs of one unchanged version came out. A change smaller than this is not evidence of anything. Oldest first."
      />
      <Loading state={state}>
        {(rows) => {
          if (rows.length === 0) return <p className="empty">No measurements yet. Run <code>mensura noise</code> at least three times.</p>;
          const span = Math.max(0.05, ...rows.flatMap((r) => [Math.abs(r.difference.low), Math.abs(r.difference.high)]));
          const x = (v: number) => `${((v + span) / (2 * span)) * 100}%`;
          const widest = Math.max(...rows.map((r) => r.difference.high - r.difference.low));
          return (
            <>
              <div className="stats" style={{ marginBottom: 24 }}>
                <div className="stat"><span>Measurements</span><strong>{rows.length}</strong></div>
                <div className="stat"><span>Widest range</span><strong>{widest.toFixed(3)}</strong></div>
                <div className="stat"><span>Suites</span><strong>{new Set(rows.map((r) => r.suite_name)).size}</strong></div>
                <div className="stat"><span>Latest</span><strong style={{ fontSize: 15 }}>{when(rows[rows.length - 1].created_at)}</strong></div>
              </div>
              <div className="table-wrap">
                <table>
                  <thead><tr><th>When</th><th>Suite and version</th><th className="num">95% range</th><th>Range around zero (±{span.toFixed(2)})</th></tr></thead>
                  <tbody>
                    {rows.map((r) => (
                      <tr key={r.noise_id}>
                        <td className="when">{when(r.created_at)}</td>
                        <td>{r.suite_name} · {r.target_name}<div className="sub">suite {r.suite_hash.slice(0, 10)}</div></td>
                        <td className="num">{signed(r.difference.low)} to {signed(r.difference.high)}</td>
                        <td>
                          <div className="range" role="img" aria-label={`From ${signed(r.difference.low)} to ${signed(r.difference.high)}`}>
                            <span className="axis" />
                            <span className="zero" style={{ left: x(0) }} />
                            <span className="bar" style={{ left: x(r.difference.low), width: `calc(${x(r.difference.high)} - ${x(r.difference.low)})` }} />
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          );
        }}
      </Loading>
    </>
  );
}
