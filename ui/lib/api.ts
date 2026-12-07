// Types follow docs/api/openapi.yaml. All requests go to the server that served this page.
export type Verdict = "PASS" | "BLOCKED" | "ERROR";
export type Interval = { mean: number; low: number; high: number; confidence: number };
export type Page<T> = { items: T[]; next_cursor: string | null };

export type RunSummary = {
  run_id: string; suite_name: string; suite_hash: string; target_name: string; target_version: string;
  status: string; started_at: string; finished_at: string | null; repeats: number;
  cost_usd: number | null; error_count: number; verdict: Verdict | null;
};
export type ComparisonSummary = {
  comparison_id: string; suite_name: string; baseline_run_id: string; candidate_run_id: string;
  verdict: Verdict; verdict_reason: string; created_at: string;
};
export type Side = {
  run_id: string; target_name: string; target_version: string; mean_score: number | null;
  pass_rate: number | null; errors: number; mean_cost_per_call_usd: number | null;
  latency_p95_ms: number | null; models: string[];
};
export type Comparison = ComparisonSummary & {
  primary_metric: string; difference: Interval | null; tolerance: number;
  minimum_detectable_change: number | null; noise_floor: Interval | null; critical_failures: string[];
  cost_change_pct: number | null; latency_p95_change_pct: number | null;
  judge_status: "not_used" | "calibrated" | "uncalibrated" | "stale"; judge_line: string;
  warnings: string[]; reasons: { code: string; message: string }[]; baseline: Side; candidate: Side;
};
export type CaseDiff = {
  case_id: string; tags: string[]; critical: boolean; baseline_score: number | null;
  candidate_score: number | null; difference: number | null; candidate_repeats_failed: number;
  critical_failed: boolean; errored: boolean; change: "worse" | "better" | "unchanged";
};
export type RepeatResult = {
  repeat: number; output: unknown; error: string | null; passed: boolean | null; metric: number | null;
  scores: Record<string, number>; failed_checks: Record<string, string>; judge_reason: string | null;
  latency_ms: number | null; cost_usd: number | null;
};
export type CaseDetail = CaseDiff & { input: unknown; expected: unknown; baseline: RepeatResult[]; candidate: RepeatResult[] };
export type SuiteSummary = { name: string; version: string; suite_hash: string; case_count: number; critical_count: number };
export type SuiteCase = { id: string; input: unknown; expected: unknown; tags: string[]; critical: boolean };
export type Suite = SuiteSummary & { description: string; rubric_id: string | null; cases: SuiteCase[] };
export type LabellingItem = {
  case_id: string; run_id: string; repeat: number; input: unknown; expected: unknown; output: unknown;
  rubric_text: string; already_labelled: boolean;
};
export type Calibration = {
  label_count: number; minimum_labels: number; agreement: number | null; kappa: number | null;
  confusion: Record<string, Record<string, number>> | null; thresholds: { agreement: number; kappa: number };
  status: "not_enough_labels" | "calibrated" | "below_threshold" | "stale"; judge_model: string | null;
};
export type NoiseMeasurement = { noise_id: string; suite_name: string; target_name: string; created_at: string; suite_hash: string; difference: Interval };

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) { super(message); }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, { ...init, headers: { Accept: "application/json", ...(init?.headers ?? {}) } });
  const body = res.headers.get("content-type")?.includes("json") ? await res.json() : null;
  if (!res.ok) throw new ApiError(res.status, body?.code ?? "http_error", body?.message ?? `Request failed (${res.status}).`);
  return body as T;
}

export const api = {
  get: <T,>(path: string) => request<T>(path),
  putLabel: (labelId: string, body: Record<string, unknown>) =>
    request<{ label_id: string; stored: boolean }>(`/api/labels/${labelId}`, {
      method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    }),
};
