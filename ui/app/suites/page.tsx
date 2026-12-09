"use client";
import Link from "next/link";
import { Loading, useApi } from "@/components/ui";
import type { SuiteSummary } from "@/lib/api";

export default function SuitesPage() {
  const state = useApi<SuiteSummary[]>("/api/suites");
  return (
    <>
      <h1>Suites</h1>
      <p className="lead">The test cases each version is measured on. Read-only here: suites are files in the repository, changed through pull requests.</p>
      <Loading state={state}>
        {(suites) =>
          suites.length === 0 ? <p>No suites found in <code>suites/</code>.</p> : (
            <table>
              <thead><tr><th>Suite</th><th className="num">Version</th><th className="num">Cases</th><th className="num">Critical</th><th>Fingerprint</th></tr></thead>
              <tbody>
                {suites.map((s) => (
                  <tr key={s.name}>
                    <td><Link href={`/suite/?name=${encodeURIComponent(s.name)}`}>{s.name}</Link></td>
                    <td className="num">{s.version}</td>
                    <td className="num">{s.case_count}</td>
                    <td className="num">{s.critical_count}</td>
                    <td><code>{s.suite_hash.slice(0, 12)}</code></td>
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
