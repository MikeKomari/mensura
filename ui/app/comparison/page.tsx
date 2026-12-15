"use client";
import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { RangeChart } from "@/components/RangeChart";
import { Loading, VerdictIcon, WarnIcon, useApi } from "@/components/ui";
import type { CaseDetail, CaseDiff, Comparison, Page, RepeatResult } from "@/lib/api";
import { num, pct, pretty, share, signed, usd, when } from "@/lib/format";

type Filter = "all" | "worse" | "better" | "critical";

export default function ComparisonPage() {
  return <Suspense fallback={<div className="skeleton" />}><ComparisonView /></Suspense>;
}

function ComparisonView() {
  const id = useSearchParams().get("id");
  const state = useApi<Comparison>(id ? `/api/comparisons/${encodeURIComponent(id)}` : null);
  if (!id) return <p className="empty">No comparison chosen. <Link href="/">Back to comparisons</Link>.</p>;
  return (
    <Loading state={state}>
      {(c) => (
        <>
          <Link className="back" href="/"><ArrowLeft size={14} strokeWidth={2} aria-hidden /> All comparisons</Link>
          <p className="eyebrow">{c.suite_name} <span className="sep">/</span> {when(c.created_at)}</p>
          <h1>{c.candidate.target_name}@{c.candidate.target_version} <span style={{ color: "var(--faint)" }}>vs.</span> {c.baseline.target_version}</h1>
          <p className="lead">Is the new version better, or did it just change?</p>

          {c.judge_status === "uncalibrated" || c.judge_status === "stale" ? (
            <div className="note" role="note"><WarnIcon /><p><strong>Judge not calibrated, not used for blocking.</strong> {c.judge_line.replace(/^Judge not calibrated: [^.]*\.\s*/, "")}</p></div>
          ) : null}

          <section className={`hero ${c.verdict}`} aria-label="Verdict">
            <div className="hero-top">
              <div role="status" data-testid="verdict">
                <div className="hero-word"><span className="dot" aria-hidden />{c.verdict}</div>
                <p className="hero-reason">{c.verdict_reason.replace(/^[^:]+: /, "")}</p>
              </div>
              <RangeChart difference={c.difference} tolerance={c.tolerance} noise={c.noise_floor} verdict={c.verdict} />
            </div>
            <div className="stats">
              <div className="stat"><span>Change in main score</span><strong className={c.difference && c.difference.mean < 0 ? "worse" : undefined}>{signed(c.difference?.mean)}</strong></div>
              <div className="stat"><span>95% range of the change</span><strong>{c.difference ? `${signed(c.difference.low)} … ${signed(c.difference.high)}` : "n/a"}</strong></div>
              <div className="stat"><span>Blocks below</span><strong>{signed(-c.tolerance)}</strong></div>
              <div className="stat"><span>Noise floor</span><strong>{c.noise_floor ? `${signed(c.noise_floor.low)} … ${signed(c.noise_floor.high)}` : "not measured"}</strong></div>
            </div>
          </section>

          {c.reasons.length > 0 && (
            <>
              <h2>Why</h2>
              <ul className="reasons">{c.reasons.map((r) => <li key={r.code + r.message}>{r.message}</li>)}</ul>
            </>
          )}

          <h2>The numbers</h2>
          <div className="table-wrap">
            <table>
              <thead><tr><th></th><th className="num">Before · baseline</th><th className="num">After · candidate</th></tr></thead>
              <tbody>
                <tr><td>Version</td><td className="num">{c.baseline.target_name}@{c.baseline.target_version}</td><td className="num">{c.candidate.target_name}@{c.candidate.target_version}</td></tr>
                <tr><td>Main score <span className="muted">(0 to 1, higher is better)</span></td><td className="num">{num(c.baseline.mean_score)}</td><td className="num">{num(c.candidate.mean_score)}</td></tr>
                <tr><td>Answers passing</td><td className="num">{share(c.baseline.pass_rate)}</td><td className="num">{share(c.candidate.pass_rate)}</td></tr>
                <tr><td>Cost per call</td><td className="num">{usd(c.baseline.mean_cost_per_call_usd)}</td><td className="num">{usd(c.candidate.mean_cost_per_call_usd)} <span className="muted">({pct(c.cost_change_pct)})</span></td></tr>
                <tr><td>Slowest 5% of calls take at least</td><td className="num">{num(c.baseline.latency_p95_ms, 0)} ms</td><td className="num">{num(c.candidate.latency_p95_ms, 0)} ms <span className="muted">({pct(c.latency_p95_change_pct)})</span></td></tr>
                <tr><td>Errors</td><td className="num">{c.baseline.errors}</td><td className="num">{c.candidate.errors}</td></tr>
              </tbody>
            </table>
          </div>
          <p className="muted" style={{ marginTop: 12 }}>
            Critical cases: {c.critical_failures.length ? `${c.critical_failures.length} failed` : "all passed"}. Smallest change this suite can detect: {num(c.minimum_detectable_change)}.
          </p>

          {c.warnings.length > 0 && (
            <>
              <h2>Warnings</h2>
              <ul className="warnings">{c.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
            </>
          )}
          <Cases id={c.comparison_id} />
        </>
      )}
    </Loading>
  );
}

/** Colour for one case: red for worse, green for better, scaled by how much. */
function cellColor(row: CaseDiff): string {
  if (row.errored) return "var(--error)";
  const d = row.difference ?? 0;
  if (Math.abs(d) < 1e-9) return `rgba(232, 240, 235, ${0.06 + 0.14 * (row.candidate_score ?? 0)})`;
  const a = 0.35 + 0.65 * Math.min(1, Math.abs(d));
  return d < 0 ? `rgba(255, 97, 89, ${a})` : `rgba(70, 216, 146, ${a})`;
}

function CaseMap({ id, onPick }: { id: string; onPick: (caseId: string) => void }) {
  const state = useApi<Page<CaseDiff>>(`/api/comparisons/${encodeURIComponent(id)}/cases?limit=500`);
  return (
    <Loading state={state}>
      {(page) => (
        <div className="panel" style={{ padding: 0 }}>
          <div className="casemap" role="list" aria-label="Every case, coloured by change">
            {page.items.map((row) => (
              <button
                key={row.case_id}
                role="listitem"
                className={`cell${row.critical ? " crit" : ""}`}
                style={{ background: cellColor(row) }}
                title={`${row.case_id}: ${num(row.baseline_score, 2)} → ${num(row.candidate_score, 2)}${row.critical ? " (critical)" : ""}`}
                aria-label={`${row.case_id}, ${row.change}`}
                onClick={() => onPick(row.case_id)}
              />
            ))}
          </div>
          <div className="legend">
            <span><i style={{ background: "rgba(255, 97, 89, 0.9)" }} />got worse</span>
            <span><i style={{ background: "rgba(70, 216, 146, 0.9)" }} />got better</span>
            <span><i style={{ background: "rgba(232, 240, 235, 0.18)" }} />unchanged</span>
            <span><i style={{ boxShadow: "inset 0 0 0 1.5px var(--block)" }} />critical</span>
            <span>{page.items.length} cases</span>
          </div>
        </div>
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
  function pick(caseId: string) {
    setFilter("all");
    setOpen(caseId);
    requestAnimationFrame(() => document.getElementById(`case-${caseId}`)?.scrollIntoView({ behavior: "smooth", block: "start" }));
  }
  return (
    <>
      <h2>Cases</h2>
      <CaseMap id={id} onPick={pick} />
      <div className="filters" role="group" aria-label="Filter cases">
        {(Object.keys(labels) as Filter[]).map((f) => (
          <button key={f} className="btn" aria-pressed={filter === f} onClick={() => setFilter(f)}>{labels[f]}</button>
        ))}
      </div>
      <Loading state={state}>
        {(page) =>
          page.items.length === 0 ? <p className="empty">No cases match this filter.</p> : (
            <div className="table-wrap">
              <table data-testid="cases">
                <thead><tr><th>Case</th><th className="num">Before</th><th className="num">After</th><th className="num">Change</th><th></th></tr></thead>
                <tbody>
                  {page.items.map((row) => (
                    <CaseRow key={row.case_id} id={id} row={row} open={open === row.case_id} onToggle={() => setOpen(open === row.case_id ? null : row.case_id)} />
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

function CaseRow({ id, row, open, onToggle }: { id: string; row: CaseDiff; open: boolean; onToggle: () => void }) {
  return (
    <>
      <tr id={`case-${row.case_id}`} style={{ scrollMarginTop: 16 }}>
        <td>
          <code>{row.case_id}</code>
          <div>
            {row.critical && <span className="chip crit">critical{row.critical_failed ? ", failed" : ""}</span>}
            {row.tags.map((t) => <span key={t} className="chip">{t}</span>)}
          </div>
        </td>
        <td className="num">{num(row.baseline_score, 2)}</td>
        <td className="num">{num(row.candidate_score, 2)}</td>
        <td className={`num ${row.change}`}>{row.errored ? "error" : signed(row.difference, 2)}</td>
        <td className="num"><button className="btn small" aria-expanded={open} onClick={onToggle}>{open ? "Hide" : "Show answers"}</button></td>
      </tr>
      {open && (
        <tr><td colSpan={5} style={{ padding: 0 }}><CaseDetailView id={id} caseId={row.case_id} /></td></tr>
      )}
    </>
  );
}

function CaseDetailView({ id, caseId }: { id: string; caseId: string }) {
  const state = useApi<CaseDetail>(`/api/comparisons/${encodeURIComponent(id)}/cases/${encodeURIComponent(caseId)}`);
  return (
    <div className="detail">
      <Loading state={state}>
        {(d) => (
          <>
            <div className="grid2">
              <div><span className="field-label">Input</span><pre>{pretty(d.input)}</pre></div>
              <div><span className="field-label">Expected</span><pre>{pretty(d.expected)}</pre></div>
            </div>
            <div className="grid2">
              <Side title="Before" repeats={d.baseline} />
              <Side title="After" repeats={d.candidate} />
            </div>
          </>
        )}
      </Loading>
    </div>
  );
}

function Side({ title, repeats }: { title: string; repeats: RepeatResult[] }) {
  const passed = repeats.filter((r) => r.passed).length;
  return (
    <div className="side">
      <h3>{title} <span className="muted">{passed}/{repeats.length} passed</span></h3>
      {repeats.map((r) => (
        <div key={r.repeat} className={`repeat ${r.passed ? "ok" : "bad"}`}>
          <div className="repeat-head">
            <span>Repeat {r.repeat + 1}</span>
            <span>{r.error ? `error: ${r.error}` : `score ${num(r.metric, 2)} · ${r.passed ? "pass" : "fail"}`}</span>
          </div>
          <pre>{pretty(r.output)}</pre>
          {Object.entries(r.failed_checks).map(([name, detail]) => <p key={name} className="check">✕ {name}: {detail}</p>)}
          {r.judge_reason && !r.failed_checks.judge && <p className="judge">Judge: {r.judge_reason}</p>}
        </div>
      ))}
    </div>
  );
}
