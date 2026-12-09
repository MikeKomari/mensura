# Mensura UI design

No brand design was supplied; these are the neutral choices this UI is built on. Change them here and in `app/tokens.css`, not in components.

- **Mood:** a calm working tool. Facts first, no decoration. Readers may not be engineers.
- **Layout:** top bar with the product name and five links (Comparisons, Runs, Suites, Labelling, Noise); one centred column, max 1200 px.
- **Density:** tables for lists; numbers right-aligned in tabular figures.
- **Shape:** 6 px radius on controls, 8 px on panels; 1 px borders, no shadows except the focus ring.
- **Colour:** neutral greys plus one accent (blue) for links and the primary button. Verdict colours: green PASS, red BLOCKED, amber ERROR, same as the HTML report. Colour never carries meaning alone: every verdict also has its word and an icon.
- **Type:** system font stack; 15 px body; headings by size and weight, not colour.
- **Icons:** Lucide React, 16 px beside text, stroke 2.
- **Motion:** none beyond 120 ms colour transitions on hover.
- **Copy:** plain English, verdict first, say what to do next. Pages are internal: `noindex`.
