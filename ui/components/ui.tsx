"use client";
import { CircleCheck, CircleX, TriangleAlert } from "lucide-react";
import { useEffect, useState } from "react";
import { api, type Verdict } from "@/lib/api";

const ICON = { size: 16, strokeWidth: 2, "aria-hidden": true } as const;
const WORD: Record<Verdict, string> = { PASS: "Pass", BLOCKED: "Blocked", ERROR: "Error" };

export function VerdictIcon({ verdict, size = 16 }: { verdict: Verdict; size?: number }) {
  const props = { ...ICON, size };
  if (verdict === "PASS") return <CircleCheck {...props} />;
  if (verdict === "BLOCKED") return <CircleX {...props} />;
  return <TriangleAlert {...props} />;
}

export function VerdictBadge({ verdict }: { verdict: Verdict | null }) {
  if (!verdict) return <span className="none">none</span>;
  return (
    <span className={`verdict ${verdict}`}>
      <VerdictIcon verdict={verdict} />
      {WORD[verdict]}
    </span>
  );
}

export function WarnIcon() {
  return <TriangleAlert {...ICON} />;
}

type State<T> = { data: T | null; error: string | null; loading: boolean };

/** Fetch once per key; `key` null means "not ready yet". */
export function useApi<T>(path: string | null, reloadKey = 0): State<T> {
  const [state, setState] = useState<State<T>>({ data: null, error: null, loading: path !== null });
  useEffect(() => {
    if (path === null) return;
    let live = true;
    setState((s) => ({ ...s, loading: true, error: null }));
    api.get<T>(path).then(
      (data) => live && setState({ data, error: null, loading: false }),
      (err: Error) => live && setState({ data: null, error: err.message, loading: false }),
    );
    return () => { live = false; };
  }, [path, reloadKey]);
  return state;
}

export function Loading<T>({ state, children }: { state: State<T>; children: (data: T) => React.ReactNode }) {
  if (state.error) return <div className="error-box" role="alert">Could not load this: {state.error}</div>;
  if (state.loading || state.data === null) return <div className="skeleton" aria-live="polite" aria-label="Loading" />;
  return <>{children(state.data)}</>;
}

export function PageHeader({ eyebrow, title, lead }: { eyebrow: React.ReactNode; title: React.ReactNode; lead?: React.ReactNode }) {
  return (
    <header>
      <p className="eyebrow">{eyebrow}</p>
      <h1>{title}</h1>
      {lead && <p className="lead">{lead}</p>}
    </header>
  );
}
