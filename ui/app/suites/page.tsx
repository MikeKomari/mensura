"use client";
import Link from "next/link";
import { Loading, PageHeader, useApi } from "@/components/ui";
import type { SuiteSummary } from "@/lib/api";

export default function SuitesPage() {
  const state = useApi<SuiteSummary[]>("/api/suites");
  return (
    <>
      <PageHeader
        eyebrow={<>Test cases <span className="sep">/</span> suites</>}
        title="Suites"
        lead="The test cases each version is measured on. Read-only here: suites are files in the repository, changed through pull requests."
      />
      <Loading state={state}>
        {(suites) =>
          suites.length === 0 ? <p className="empty">No suites found in <code>suites/</code>.</p> : (
            <div className="cards">
              {suites.map((s) => (
                <Link key={s.name} className="card" href={`/suite/?name=${encodeURIComponent(s.name)}`}>
                  <span className="title">{s.name}</span>
                  <div className="sub mono muted">fingerprint {s.suite_hash.slice(0, 12)}</div>
                  <dl>
                    <div><dt>Version</dt><dd>{s.version}</dd></div>
                    <div><dt>Cases</dt><dd>{s.case_count}</dd></div>
                    <div><dt>Critical</dt><dd style={{ color: s.critical_count ? "var(--block)" : undefined }}>{s.critical_count}</dd></div>
                  </dl>
                </Link>
              ))}
            </div>
          )
        }
      </Loading>
    </>
  );
}
