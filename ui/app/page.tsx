"use client";
import Link from "next/link";
import { useState } from "react";
import { Loading, VerdictBadge, useApi } from "@/components/ui";
import type { ComparisonSummary, Page, Verdict } from "@/lib/api";
import { when } from "@/lib/format";

const FILTERS: (Verdict | "")[] = ["", "BLOCKED", "ERROR", "PASS"];

export default function ComparisonsPage() {
  const [verdict, setVerdict] = useState<Verdict | "">("");
  const state = useApi<Page<ComparisonSummary>>(`/api/comparisons?limit=200${verdict ? `&verdict=${verdict}` : ""}`);
  return (
    <>
      <h1>Comparisons</h1>
      <p className="lead">Each comparison asks one question: is the new version better, or did it just change? Newest first.</p>
      <div className="filters" role="group" aria-label="Filter by verdict">
        {FILTERS.map((v) => (
          <button key={v || "all"} className="btn" aria-pressed={verdict === v} onClick={() => setVerdict(v)}>
            {v ? v.charAt(0) + v.slice(1).toLowerCase() : "All"}
          </button>
        ))}
      </div>
      <Loading state={state}>
        {(page) =>
          page.items.length === 0 ? (
            <p>No comparisons yet. Run <code>mensura compare</code> and they appear here.</p>
          ) : (
            <table>
              <thead><tr><th>Verdict</th><th>What happened</th><th>Suite</th><th>When</th></tr></thead>
              <tbody>
                {page.items.map((c) => (
                  <tr key={c.comparison_id}>
                    <td><VerdictBadge verdict={c.verdict} /></td>
                    <td><Link href={`/comparison/?id=${encodeURIComponent(c.comparison_id)}`}>{c.verdict_reason.replace(/^[^:]+: /, "")}</Link></td>
                    <td>{c.suite_name}</td>
                    <td className="num">{when(c.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )
        }
      </Loading>
    </>
  );
}
