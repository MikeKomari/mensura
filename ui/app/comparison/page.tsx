"use client";
import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { Loading, VerdictIcon, WarnIcon, useApi } from "@/components/ui";
import type { CaseDetail, CaseDiff, Comparison, Page, RepeatResult } from "@/lib/api";
import { num, pct, pretty, share, signed, usd, when } from "@/lib/format";

type Filter = "all" | "worse" | "better" | "critical";

export default function ComparisonPage() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><ComparisonView /></Suspense>;
}

function ComparisonView() {
  const id = useSearchParams().get("id");
  const state = useApi<Comparison>(id ? `/api/comparisons/${encodeURIComponent(id)}` : null);
  if (!id) return <p>No comparison chosen. <Link href="/">Back to comparisons</Link>.</p>;
  return (
    <Loading state={state}>
      {(c) => (
        <>
          <p><Link href="/"><ArrowLeft size={16} strokeWidth={2} aria-hidden style={{ verticalAlign: "-3px" }} /> All comparisons</Link></p>
          <h1>{c.suite_name}: {c.candidate.target_name}@{c.candidate.target_version} vs. {c.baseline.target_version}</h1>
          {c.judge_status === "uncalibrated" || c.judge_status === "stale" ? (
            <div className="banner warn" role="note"><WarnIcon /><p><strong>Judge not calibrated, not used for blocking.</strong> {c.judge_line.replace(/^Judge not calibrated: [^.]*\.\s*/, "")}</p></div>
          ) : null}
          <div className={`banner ${c.verdict}`} role="status" data-testid="verdict">
            <VerdictIcon verdict={c.verdict} size={20} />
            <p><strong>{c.verdict}</strong>: {c.verdict_reason.replace(/^[^:]+: /, "")}</p>
          </div>
          {c.reasons.length > 0 && (
            <>
              <h2>Why</h2>
              <ul>{c.reasons.map((r) => <li key={r.code + r.message}>{r.message}</li>)}</ul>
            </>
          )}
          <h2>The numbers</h2>
          <div className="stats">
            <div><span className="muted">Change in main score</span><strong>{signed(c.difference?.mean)}</strong></div>
            <div><span className="muted">95% range of the change</span><strong>{c.difference ? `${signed(c.difference.low)} to ${signed(c.difference.high)}` : "n/a"}</strong></div>
            <div><span className="muted">Blocks below</span><strong>{signed(-c.tolerance)}</strong></div>
            <div><span className="muted">Noise floor (same version twice)</span><strong>{c.noise_floor ? `${signed(c.noise_floor.low)} to ${signed(c.noise_floor.high)}` : "not measured"}</strong></div>
          </div>
          <table>
            <thead><tr><th></th><th>Before (baseline)</th><th>After (candidate)</th></tr></thead>
            <tbody>
              <tr><td>Version</td><td><code>{c.baseline.target_name}@{c.baseline.target_version}</code></td><td><code>{c.candidate.target_name}@{c.candidate.target_version}</code></td></tr>
              <tr><td>Main score (0 to 1, higher is better)</td><td className="num">{num(c.baseline.mean_score)}</td><td className="num">{num(c.candidate.mean_score)}</td></tr>
              <tr><td>Answers passing</td><td className="num">{share(c.baseline.pass_rate)}</td><td className="num">{share(c.candidate.pass_rate)}</td></tr>
              <tr><td>Cost per call</td><td className="num">{usd(c.baseline.mean_cost_per_call_usd)}</td><td className="num">{usd(c.candidate.mean_cost_per_call_usd)} ({pct(c.cost_change_pct)})</td></tr>
              <tr><td>Slowest 5% of calls take at least</td><td className="num">{num(c.baseline.latency_p95_ms, 0)} ms</td><td className="num">{num(c.candidate.latency_p95_ms, 0)} ms ({pct(c.latency_p95_change_pct)})</td></tr>
              <tr><td>Errors</td><td className="num">{c.baseline.errors}</td><td className="num">{c.candidate.errors}</td></tr>
            </tbody>
          </table>
          <p className="muted">Critical cases: {c.critical_failures.length ? `failed: ${c.critical_failures.join(", ")}` : "all passed"}. Smallest change this suite can detect: {num(c.minimum_detectable_change)}. Compared {when(c.created_at)}.</p>
          {c.warnings.length > 0 && (
            <>
              <h2>Warnings</h2>
              <ul>{c.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
            </>
          )}
          <Cases id={c.comparison_id} />
        </>
      )}
    </Loading>
  );
}

function Cases({ id }: { id: string }) {
  const [filter, setFilter] = useState<Filter>("all");
  const [open, setOpen] = useState<string | null>(null);
  const query = filter === "all" ? "" : filter === "critical" ? "&critical=true" : `&change=${filter}`;
  const state = useApi<Page<CaseDiff>>(`/api/comparisons/${encodeURIComponent(id)}/cases?limit=500${query}`);
  const labels: Record<Filter, string> = { all: "All", worse: "Got worse", better: "Got better", critical: "Critical" };
  return (
    <>
      <h2>Cases</h2>
      <div className="filters" role="group" aria-label="Filter cases">
        {(Object.keys(labels) as Filter[]).map((f) => (
          <button key={f} className="btn" aria-pressed={filter === f} onClick={() => setFilter(f)}>{labels[f]}</button>
        ))}
      </div>
      <Loading state={state}>
        {(page) =>
          page.items.length === 0 ? <p>No cases match this filter.</p> : (
            <table data-testid="cases">
              <thead><tr><th>Case</th><th className="num">Before</th><th className="num">After</th><th className="num">Change</th><th></th></tr></thead>
              <tbody>
                {page.items.map((row) => (
                  <CaseRow key={row.case_id} id={id} row={row} open={open === row.case_id} onToggle={() => setOpen(open === row.case_id ? null : row.case_id)} />
                ))}
              </tbody>
            </table>
          )
        }
      </Loading>
    </>
  );
}

function CaseRow({ id, row, open, onToggle }: { id: string; row: CaseDiff; open: boolean; onToggle: () => void }) {
  return (
    <>
      <tr>
        <td>
          <code>{row.case_id}</code>{" "}
          {row.critical && <span className="chip crit">critical{row.critical_failed ? ", failed" : ""}</span>}
          {row.tags.map((t) => <span key={t} className="chip">{t}</span>)}
        </td>
        <td className="num">{num(row.baseline_score, 2)}</td>
        <td className="num">{num(row.candidate_score, 2)}</td>
        <td className={`num ${row.change}`}>{row.errored ? "error" : signed(row.difference, 2)}</td>
        <td><button className="btn" aria-expanded={open} onClick={onToggle}>{open ? "Hide" : "Show answers"}</button></td>
      </tr>
      {open && (
        <tr><td colSpan={5}><CaseDetailView id={id} caseId={row.case_id} /></td></tr>
      )}
    </>
  );
}

function CaseDetailView({ id, caseId }: { id: string; caseId: string }) {
  const state = useApi<CaseDetail>(`/api/comparisons/${encodeURIComponent(id)}/cases/${encodeURIComponent(caseId)}`);
  return (
    <Loading state={state}>
      {(d) => (
        <div>
          <div className="grid2">
            <div><span className="muted">Input</span><pre>{pretty(d.input)}</pre></div>
            <div><span className="muted">Expected</span><pre>{pretty(d.expected)}</pre></div>
          </div>
          <div className="grid2">
            <Side title="Before" repeats={d.baseline} />
            <Side title="After" repeats={d.candidate} />
          </div>
        </div>
      )}
    </Loading>
  );
}

function Side({ title, repeats }: { title: string; repeats: RepeatResult[] }) {
  return (
    <div>
      <strong>{title}</strong>
      {repeats.map((r) => (
        <div key={r.repeat}>
          <p className="muted">
            Repeat {r.repeat + 1}: {r.error ? `error: ${r.error}` : `score ${num(r.metric, 2)}, ${r.passed ? "pass" : "fail"}`}
          </p>
          <pre>{pretty(r.output)}</pre>
          {Object.entries(r.failed_checks).map(([name, detail]) => <p key={name} className="muted">{name}: {detail}</p>)}
          {r.judge_reason && !r.failed_checks.judge && <p className="muted">Judge: {r.judge_reason}</p>}
        </div>
      ))}
    </div>
  );
}
