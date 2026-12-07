"use client";
import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { Loading, useApi } from "@/components/ui";
import type { Suite } from "@/lib/api";
import { pretty } from "@/lib/format";

export default function SuitePage() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><SuiteView /></Suspense>;
}

function SuiteView() {
  const name = useSearchParams().get("name");
  const state = useApi<Suite>(name ? `/api/suites/${encodeURIComponent(name)}` : null);
  if (!name) return <p>No suite chosen. <Link href="/suites/">Back to suites</Link>.</p>;
  return (
    <Loading state={state}>
      {(s) => (
        <>
          <p><Link href="/suites/"><ArrowLeft size={16} strokeWidth={2} aria-hidden style={{ verticalAlign: "-3px" }} /> All suites</Link></p>
          <h1>{s.name}</h1>
          <p className="lead">{s.description || "No description."} {s.case_count} cases, {s.critical_count} critical.</p>
          <table>
            <thead><tr><th>Case</th><th>Input</th><th>Expected</th></tr></thead>
            <tbody>
              {s.cases.map((c) => (
                <tr key={c.id}>
                  <td><code>{c.id}</code><div>{c.critical && <span className="chip crit">critical</span>}{c.tags.map((t) => <span key={t} className="chip">{t}</span>)}</div></td>
                  <td><pre>{pretty(c.input)}</pre></td>
                  <td><pre>{pretty(c.expected)}</pre></td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </Loading>
  );
}
