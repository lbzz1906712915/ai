---
name: report-page
description: "Source-backed report, memo, research note, or operating update delivered as editable static HTML: narrative sections, calm typography, optional ECharts figures, tables, images, Mermaid diagrams, dynamic side table of contents. Use when the user wants a report page, document page, weekly digest, data interpretation page; 报告、简报、周报、研究笔记、数据分析页、可视化文档。"
---

# Report Page

## What this is

A report or document that reads like the deliverable the user actually asked for: narrative sections, calm typography, useful blocks, source-backed evidence, charts/tables/images/diagrams where they serve the reading task.

- **Delivery format is hand-authored static HTML**, not a purpose. Default to one `index.html` plus lightweight local assets. Never write a Python generator or a hidden CMS/app runtime — the page source is the source of truth and must stay directly editable.
- **Genres vary**: research report, strategy memo, company/market brief, technical or product note, operating update, data interpretation page, newsletter, digest, case study. Infer the genre first; it decides the structure.
- **Not** primarily a dashboard, slide deck, landing page, marketing site, or app scaffold.
- **Components are tools, not a layout recipe.** Don't default to summary → metrics → chart → table. Use `text`, `callout`, `metric`, `chart`, `table`, `image`, `diagram`, `note`, `sources` only where that form beats prose.
- **The opening earns its shape.** Header, callout, and metric components are available, not a default header package. Choose deliberately: memo lead, dated briefing note, narrative scene-setter, decision-first paragraph, source note, visual lead. Put dates, source scope, participants, and caveats in prose, captions, notes, or sources — not as pill-shaped header badges. Don't mechanically label the first section "Executive Summary" / "导读".

## Workflow

1. Infer reader, purpose, depth, tone, and the interpretation or explanation the user probably wants — plus the content genre. Let the genre shape the page.
2. Create one folder per page (`<page-slug>/`) with `index.html` as the entry file; everything page-specific stays inside it.
3. Draft a page spine that fits the genre: context, core question or promise, thesis or editorial angle when useful, evidence path, useful visuals, limits. A reader-facing digest or newsletter doesn't need a thesis/metric/chart skeleton.
4. Inspect provided data, files, links, screenshots, and research sources; confirm URLs, dates, units, and material caveats.
5. Put reviewed data in `data/`, page images in `images/`. For news, digests, roundups, product briefs, and repeated item cards, actively look for real source-backed images (article images, official pages, OG/Twitter metadata, user assets). Download reliable ones locally; if none exist, omit the image — never logos, flags, generated placeholders, or decorative stand-ins.
6. Copy the assets the page needs (see Template Architecture).
7. Hand-author `index.html`: choose each section's job, evidence, depth, and natural form, then express blocks in HTML with stable classes (`doc-block`, `doc-callout`, `doc-metrics`, `doc-chart`, `doc-table`, `doc-diagram`, `doc-note`, `doc-sources`). Keep prose, tables, sources, Mermaid source, and chart JSON readable inline.
8. Run the sanity checks in Final Checks, then deliver.

## Reference index

Read only the file the current step needs.

| File | Read before |
| --- | --- |
| `references/output-layout.md` | creating the folder, naming files, deciding the deliverable layout |
| `references/story-planning.md` | deciding depth, story spine, section order, evidence mix |
| `references/page-structure.md` | changing page blocks, section composition, or document DOM |
| `references/media-and-diagrams.md` | adding images, figures, workflow/architecture maps, Mermaid blocks |
| `references/data-and-charts.md` | changing chart data, inline JSON payloads, ECharts options, source notes, current-information assumptions |
| `references/chart-selection.md` | choosing chart families or deciding a table/prose block is clearer |
| `references/visual-interactions.md` | changing CSS, TOC behavior, hover controls, chart menus, Mermaid behavior, mobile layout |

## Template architecture

All paths below are relative to the delivered page folder: copy the runtime files from this skill's own `assets/` folder into the page, never link across the repo.

- `index.html` — editable page body: prose, tables, sources, nearby chart JSON.
- `assets/doc.css` — document typography, spacing, Notion-like block styling, chart frames, tables, notes, responsive behavior.
- `assets/doc.js` — TOC behavior, Mermaid and ECharts initialization, hover chart menus, resize handling.
- `assets/mermaid.min.js` — required local runtime when Mermaid diagrams are present.
- `assets/echarts.min.js` — required local runtime when quantitative charts are present.

Both runtimes are bundled locally, preferred over CDN so the folder works from `file://` and stays self-contained. Prefer external local asset files over inlining a runtime into `index.html`.

## Hard rules

1. **Quantitative charts render through ECharts.** No static SVG, CSS bars, canvas drawing, or image snapshots unless the user explicitly asks for a static figure or ECharts genuinely cannot run and the fallback is documented.
2. **Keep chart data close to the chart** — a `<script type="application/json">` block or a small local JSON file — with only the minimal page-specific option logic added in `doc.js` or a tiny page script.
3. **Mermaid source stays visible** in `<pre class="mermaid">` inside a `doc-diagram` figure. Use it for workflow, architecture, sequence, state, decision, taxonomy, and dependency diagrams when the notation is clearer and easier to maintain than hand-authored SVG.
4. **Never hide prose** in Python strings, JSON-only payloads, or generated templates. The source should look like a document.
5. **Keep the visual and interaction contract intact** unless the user explicitly asks to redesign the document system.
6. **No alternate exports, dashboards, hosted pages, or app scaffolds** unless asked.
7. **Deliver the path as a link:** in the final response give `index.html` as a `file://` Markdown link so the reading app opens it directly.

## Final checks

- Output path matches the task: hand-authored static HTML in its own folder, `index.html` as the entry, opens standalone from `file://` with no build step; final response links it as `file://`.
- `doc.css` and `doc.js` exist; `mermaid.min.js` exists when diagrams are used; `echarts.min.js` exists when charts are used; chart JSON parses; local links and images resolve; headings drive the TOC rather than hard-coded titles; no placeholder, stale sample text, stale dates, or visible debug labels.
- Every quantitative chart container has a registered chart factory and initial chart type; menus use the lightweight hover style; alternate chart types work; charts and tables carry captions with units and source context.
- Images and diagrams have captions, source context, and a readable mobile layout; digests and item cards use source-backed local images when reliable ones exist, and intentionally omit them otherwise.
- Genre fit: the opening is authored for this document, not assembled from a reusable header package; subtitle, callout, or metric strip near the top each has a reader-facing job prose couldn't do better; metadata isn't decorative badges; KPI strips are sized to the evidence rather than forced into four cards; components that would push the page into the wrong genre are omitted. No Data Source modals — concise visible source notes instead.
- Structure matches the inferred genre and expected depth: a newsletter, digest, research memo, technical note, and data report must not share the same opening pattern or evidence layout.
- Current topics carry explicit, current dates for the subject and the sources.
- Mobile and desktop layouts have no text overlap or broken chart sizing when browser inspection is available.
