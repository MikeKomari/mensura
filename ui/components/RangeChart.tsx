import type { Interval, Verdict } from "@/lib/api";
import { signed } from "@/lib/format";

const COLOR: Record<Verdict, string> = { PASS: "var(--pass)", BLOCKED: "var(--block)", ERROR: "var(--error)" };

/**
 * The gate decision drawn on one axis: the zone where a drop blocks, the noise floor around zero,
 * and the 95% range of the measured change. A reader sees why without reading a number.
 */
export function RangeChart({ difference, tolerance, noise, verdict }: {
  difference: Interval | null; tolerance: number; noise: Interval | null; verdict: Verdict;
}) {
  const W = 560, H = 150, PAD = 24, Y = 78;
  const extent = Math.max(
    tolerance * 2,
    ...(difference ? [Math.abs(difference.low), Math.abs(difference.high)] : []),
    ...(noise ? [Math.abs(noise.low), Math.abs(noise.high)] : []),
    0.1,
  );
  const span = Math.ceil(extent * 10 * 1.15) / 10;
  const x = (v: number) => PAD + ((v + span) / (2 * span)) * (W - 2 * PAD);
  const ticks = [-span, -span / 2, 0, span / 2, span];
  const color = COLOR[verdict];
  const label = difference
    ? `Change ${signed(difference.mean)}, 95% range ${signed(difference.low)} to ${signed(difference.high)}; blocks below ${signed(-tolerance)}`
    : "No measured change";
  return (
    <svg className="chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label}>
      <defs>
        <pattern id="hatch" width="6" height="6" patternTransform="rotate(45)" patternUnits="userSpaceOnUse">
          <line x1="0" y1="0" x2="0" y2="6" stroke="var(--block)" strokeOpacity="0.35" strokeWidth="2" />
        </pattern>
      </defs>
      {/* Block zone: a drop beyond the tolerance */}
      <rect x={x(-span)} y={30} width={x(-tolerance) - x(-span)} height={72} fill="url(#hatch)" />
      <text x={x(-span) + 6} y={24}>blocks</text>
      <line x1={x(-tolerance)} x2={x(-tolerance)} y1={26} y2={106} stroke="var(--block)" strokeDasharray="4 4" />
      <text x={x(-tolerance) + 6} y={24}>tolerance {signed(-tolerance)}</text>
      {/* Noise floor: the same version compared with itself */}
      {noise && (
        <>
          <rect x={x(noise.low) - 1} y={52} width={Math.max(2, x(noise.high) - x(noise.low)) + 2} height={52} fill="var(--ink)" opacity="0.08" rx="3" />
          <text x={x(noise.high) + 6} y={112}>noise floor</text>
        </>
      )}
      {/* Axis */}
      <line x1={PAD} x2={W - PAD} y1={Y} y2={Y} stroke="var(--line-strong)" />
      {ticks.map((t) => (
        <g key={t}>
          <line x1={x(t)} x2={x(t)} y1={Y - (t === 0 ? 30 : 4)} y2={Y + (t === 0 ? 30 : 4)} stroke={t === 0 ? "var(--ink)" : "var(--line-strong)"} />
          <text x={x(t)} y={H - 8} textAnchor="middle">{t === 0 ? "0" : signed(t, 2)}</text>
        </g>
      ))}
      {/* Measured change */}
      {difference && (
        <g style={{ color }}>
          <rect x={x(difference.low)} y={Y - 7} width={Math.max(3, x(difference.high) - x(difference.low))} height={14} rx="7" fill="currentColor" opacity="0.3" />
          <line x1={x(difference.low)} x2={x(difference.high)} y1={Y} y2={Y} stroke="currentColor" strokeWidth="2" />
          <line x1={x(difference.low)} x2={x(difference.low)} y1={Y - 9} y2={Y + 9} stroke="currentColor" strokeWidth="2" />
          <line x1={x(difference.high)} x2={x(difference.high)} y1={Y - 9} y2={Y + 9} stroke="currentColor" strokeWidth="2" />
          <circle cx={x(difference.mean)} cy={Y} r="6" fill="currentColor" stroke="var(--bg)" strokeWidth="2" />
          <text className="lbl-strong" x={x(difference.mean)} y={Y - 16} textAnchor="middle">{signed(difference.mean)}</text>
        </g>
      )}
    </svg>
  );
}
