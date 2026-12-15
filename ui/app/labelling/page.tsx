"use client";
import { ThumbsDown, ThumbsUp } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Loading, PageHeader, useApi } from "@/components/ui";
import { api, type Calibration, type LabellingItem, type Suite, type SuiteSummary } from "@/lib/api";
import { pretty, share } from "@/lib/format";

const NAME_KEY = "mensura.labeller";
const QUEUE_LIMIT = 500;

export default function LabellingPage() {
  const suites = useApi<SuiteSummary[]>("/api/suites");
  const [suiteName, setSuiteName] = useState<string>("");
  useEffect(() => {
    if (!suiteName && suites.data?.length) setSuiteName(suites.data[0].name);
  }, [suites.data, suiteName]);
  const suite = useApi<Suite>(suiteName ? `/api/suites/${encodeURIComponent(suiteName)}` : null);
  return (
    <>
      <PageHeader
        eyebrow={<>Judge calibration <span className="sep">/</span> blind labels</>}
        title="Labelling"
        lead="Say whether each answer is good, using the rubric. Your labels decide whether the LLM judge can be trusted to block a release. You see answers from different versions mixed together and unnamed, so you cannot favour one."
      />
      <Loading state={suites}>
        {(list) => (
          <label className="toolbar"><span className="field-label">Suite</span>
            <select value={suiteName} onChange={(e) => setSuiteName(e.target.value)}>
              {list.map((s) => <option key={s.name}>{s.name}</option>)}
            </select>
          </label>
        )}
      </Loading>
      {suiteName && (
        <Loading state={suite}>
          {(s) => s.rubric_id ? <Labeller suite={s.name} rubric={s.rubric_id} /> : <p className="empty">This suite has no LLM judge, so there is nothing to label.</p>}
        </Loading>
      )}
    </>
  );
}

function Labeller({ suite, rubric }: { suite: string; rubric: string }) {
  const [reload, setReload] = useState(0);
  const qs = `suite=${encodeURIComponent(suite)}&rubric=${encodeURIComponent(rubric)}`;
  const queue = useApi<LabellingItem[]>(`/api/labelling/queue?${qs}&limit=${QUEUE_LIMIT}`, reload);
  const calibration = useApi<Calibration>(`/api/calibration?${qs}`, reload);
  const [name, setName] = useState("");
  useEffect(() => setName(localStorage.getItem(NAME_KEY) ?? ""), []);
  const item = useMemo(() => queue.data?.find((i) => !i.already_labelled) ?? null, [queue.data]);
  const remaining = queue.data?.filter((i) => !i.already_labelled).length ?? 0;
  return (
    <>
      <Loading state={calibration}>{(c) => <CalibrationCard c={c} />}</Loading>
      <p className="toolbar">
        <label><span className="field-label">Your name</span>
          <input type="text" value={name} maxLength={100} onChange={(e) => { setName(e.target.value); localStorage.setItem(NAME_KEY, e.target.value); }} placeholder="Shown next to your labels" />
        </label>
      </p>
      <Loading state={queue}>
        {() =>
          item === null ? (
            <p className="empty">Nothing left to label. Run more versions on this suite to get new answers.</p>
          ) : (
            <Item key={`${item.run_id}:${item.case_id}:${item.repeat}`} item={item} suite={suite} rubric={rubric} labeller={name.trim()} remaining={remaining} onSaved={() => setReload((n) => n + 1)} />
          )
        }
      </Loading>
    </>
  );
}

function CalibrationCard({ c }: { c: Calibration }) {
  const text = {
    not_enough_labels: `${c.label_count} of at least ${c.minimum_labels} labels so far. The judge is not used for blocking until there are enough.`,
    stale: `${c.label_count} labels. Run \`mensura calibrate\` to measure the judge against them, then commit the record.`,
    calibrated: `The judge agrees with people on ${share(c.agreement)} of ${c.label_count} labels (kappa ${c.kappa?.toFixed(2)}). It may block releases.`,
    below_threshold: `The judge agrees on ${share(c.agreement)} (kappa ${c.kappa?.toFixed(2) ?? "n/a"}), below the ${share(c.thresholds.agreement)} and ${c.thresholds.kappa} needed. It is not used for blocking.`,
  }[c.status];
  const progress = Math.min(1, c.label_count / Math.max(1, c.minimum_labels));
  return (
    <div className="panel" data-testid="calibration">
      <div style={{ display: "flex", justifyContent: "space-between", gap: 16, flexWrap: "wrap" }}>
        <span className="field-label">Judge status · {c.judge_model}</span>
        <span className="mono" style={{ color: c.status === "calibrated" ? "var(--pass)" : "var(--error)" }}>{c.status.replace(/_/g, " ")}</span>
      </div>
      <p style={{ margin: "8px 0 0" }}>{text}</p>
      {c.status === "not_enough_labels" && <div className="progress" aria-hidden><span style={{ width: `${progress * 100}%` }} /></div>}
    </div>
  );
}

function Item({ item, suite, rubric, labeller, remaining, onSaved }: {
  item: LabellingItem; suite: string; rubric: string; labeller: string; remaining: number; onSaved: () => void;
}) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // One id per item and verdict: a retry after a network error re-sends the same id, so the
  // server stores the label once (PUT is idempotent).
  const ids = useRef<Record<string, string>>({});
  async function save(verdict: "pass" | "fail") {
    if (!labeller) { setError("Enter your name first."); return; }
    ids.current[verdict] ??= crypto.randomUUID();
    setBusy(true); setError(null);
    try {
      await api.putLabel(ids.current[verdict], { suite, rubric, case_id: item.case_id, run_id: item.run_id, repeat: item.repeat, labeller, verdict, note });
      onSaved();
    } catch (e) {
      setError(`Not saved: ${(e as Error).message} Try again; it will not be stored twice.`);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="panel" aria-label="Answer to label">
      <div className="repeat-head" style={{ marginBottom: 16 }}>
        <span>case <code>{item.case_id}</code></span>
        <span>{remaining >= QUEUE_LIMIT ? `${QUEUE_LIMIT}+` : remaining} answer(s) left to label</span>
      </div>
      <div className="grid2">
        <div><span className="field-label">Customer request</span><pre>{pretty(item.input)}</pre></div>
        <div><span className="field-label">Reference</span><pre>{pretty(item.expected)}</pre></div>
      </div>
      <span className="field-label">Answer · version hidden</span>
      <pre data-testid="answer" style={{ borderColor: "var(--line-strong)", fontSize: 14 }}>{pretty(item.output)}</pre>
      <details style={{ margin: "8px 0 16px" }}><summary className="field-label" style={{ cursor: "pointer" }}>Rubric</summary><pre>{item.rubric_text}</pre></details>
      <label style={{ display: "block" }}><span className="field-label">Note (optional)</span><textarea value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} /></label>
      <div style={{ display: "flex", gap: 12, marginTop: 16, flexWrap: "wrap" }}>
        <button className="btn pass big" disabled={busy} onClick={() => save("pass")}><ThumbsUp size={18} strokeWidth={2} aria-hidden />Good (pass)</button>
        <button className="btn fail big" disabled={busy} onClick={() => save("fail")}><ThumbsDown size={18} strokeWidth={2} aria-hidden />Not good (fail)</button>
      </div>
      {error && <p className="error-box" role="alert">{error}</p>}
    </section>
  );
}
