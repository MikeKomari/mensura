export const num = (v: number | null | undefined, digits = 3) => (v == null ? "n/a" : v.toFixed(digits));
export const signed = (v: number | null | undefined, digits = 3) => (v == null ? "n/a" : (v > 0 ? "+" : "") + v.toFixed(digits));
export const pct = (v: number | null | undefined) => (v == null ? "n/a" : `${v > 0 ? "+" : ""}${v.toFixed(0)}%`);
export const share = (v: number | null | undefined) => (v == null ? "n/a" : `${(v * 100).toFixed(0)}%`);
export const usd = (v: number | null | undefined) => (v == null ? "not reported" : `$${v.toFixed(6)}`);
export const when = (iso: string | null | undefined) => (iso ? iso.replace("T", " ").replace(/\+00:00$|Z$/, " UTC").slice(0, 20) : "n/a");
export const pretty = (v: unknown) => (typeof v === "string" ? v : JSON.stringify(v, null, 2));
