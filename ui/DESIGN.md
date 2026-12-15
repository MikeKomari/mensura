# Mensura UI design

The choices this UI is built on. Change them here and in `app/tokens.css`, not in components.

- **Mood:** a dark measuring instrument. The verdict comes first, the evidence right under it. Readers may not be engineers.
- **References:** Vercel deployment checks (verdict first, one status colour), Braintrust experiment diffs (case-by-case before/after), lab instrument panels (mono readouts on a dark field).
- **Layout:** a left rail with the product mark and five numbered links (Comparisons, Runs, Suites, Labelling, Noise); content column max 1240 px. Below 900 px the rail becomes a top bar.
- **Signature:** the range chart on each comparison: the block zone (hatched), the tolerance line, the noise floor band and the 95% range of the change on one axis. Below it, a case map: one square per case, red for worse, green for better, critical cases ringed.
- **Density:** tables for lists; numbers right-aligned in Geist Mono with tabular figures.
- **Shape:** 6 px radius on controls, 10 px on panels, 14 px on the verdict hero; 1 px hairlines, no drop shadows.
- **Colour:** near-black background with a faint 48 px grid; one accent (signal lime `#c6f26b`) for the current page, focus and data bars. Verdict colours: green PASS, red BLOCKED, amber ERROR. Colour never carries meaning alone: every verdict also has its word and an icon.
- **Type:** Instrument Sans for text and headings, Geist Mono for numbers, labels and code. Both self-hosted (fontsource), so the UI works offline.
- **Icons:** Lucide React, 14–18 px beside text, stroke 2.
- **Motion:** a 500 ms rise on page load, a slow pulse on the verdict dot, 120 ms colour transitions. All of it off under `prefers-reduced-motion`.
- **Copy:** plain English, verdict first, say what to do next. Pages are internal: `noindex`.
