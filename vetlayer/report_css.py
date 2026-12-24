# ruff: noqa: E501
"""The stylesheet of the HTML report.

It is cut from the site's stylesheet (the light column of the tokens, the base rules and only the
rules the report uses) with the same class names, so the site can show the same markup with its
own file. Nothing here loads anything: no `@font-face`, no `url()`, no `@import`; the fonts are
the fallbacks of the design tokens. Light only, and one breakpoint, at 640px. `tests/test_html_report.py`
checks the contrast of every pair of colors, that every class of the markup has a rule and the
other way round, and that red and yellow appear only in chips, tiles and signs.
"""

REPORT_CSS = """\
:root {
  color-scheme: light;
  --ground: #D3E6D9;
  --ground2: #C7DDCF;
  --sheet: #F3F8F3;
  --sheet2: #E4EFE7;
  --field: #FAFCFA;
  --ink: #10231C;
  --soft: #394E45;
  --faint: #55695F;
  --line: #A9C7B5;
  --line2: #86AD98;
  --accent: #0A5A42;
  --on-accent: #FFFFFF;
  --link: #0A5A42;
  --crit: #8A2A23;
  --crit-tint: #F1D8D0;
  --warn: #644A00;
  --warn-tint: #F0E3B0;
  --ok: #0A5A42;
  --ok-tint: #CDE4D5;
  --need: #4A6157;
  --code-bg: #0B2A21;
  --code-ink: #DCEBE1;
  --code-dim: #8FB3A1;
  --mast-bg: #0B382B;
  --mast-ink: #E4F1E8;
  --sans: system-ui, -apple-system, "Segoe UI", Roboto, Arial, sans-serif;
  --mono: ui-monospace, "SF Mono", Menlo, Consolas, monospace;
}

/* base */
*, *::before, *::after { box-sizing: border-box; }
html { background: var(--ground); }
body { margin: 0; background: var(--ground); color: var(--ink); font: 400 17px/1.5 var(--sans); -webkit-font-smoothing: antialiased; }
:where(h1, h2, h3, p, dl, dd, ol, ul) { margin: 0; padding: 0; }
:where(a) { color: var(--link); text-decoration-thickness: 1.5px; text-underline-offset: 3px; }
:where(code) { font-family: var(--mono); font-size: .88em; }
:focus-visible { outline: 3px solid var(--accent); outline-offset: 2px; }
h1, h2, h3, .lead, .sub, p, li, td, th, dd, dt, .tn, .rid, summary, .chip, .meta, .names code { overflow-wrap: anywhere; }
mark { background: none; color: inherit; font-weight: 700; text-decoration: underline; text-decoration-thickness: 1.5px; text-underline-offset: 3px; }
.wrap { width: min(1180px, 100% - clamp(40px, 20vw - 128px, 128px)); margin-inline: auto; }
.vh { position: absolute; width: 1px; height: 1px; margin: -1px; padding: 0; border: 0; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
.sprite { position: absolute; width: 0; height: 0; overflow: hidden; }
.soft { color: var(--soft); }

/* type */
.h1 { font-weight: 800; text-wrap: balance; }
.h1.sm { font-size: 46px; line-height: 1; letter-spacing: -.018em; }
.h2 { font-weight: 700; font-size: 34px; line-height: 1.12; letter-spacing: -.012em; text-wrap: balance; }
.h3 { font-weight: 700; font-size: 20px; line-height: 1.25; }
.lead { font-size: 38px; font-weight: 700; line-height: 1.1; letter-spacing: -.014em; text-wrap: balance; max-width: 22ch; margin-top: 10px; }
.lead.long { max-width: 30ch; }
.sub { color: var(--soft); max-width: 62ch; margin-top: 12px; }
.k { font-size: 14.5px; font-weight: 700; color: var(--soft); }
.note { font-size: 15px; color: var(--soft); margin-top: 14px; }

/* buttons, status signs and chips */
a.btn.ghost { display: inline-block; border: 1.5px solid var(--line2); border-radius: 6px; background: transparent; color: var(--ink); font: 500 15px/1 var(--sans); padding: 9.5px 12.5px; text-decoration: none; white-space: nowrap; }
.g { width: 16px; height: 16px; flex: none; display: block; }
.chip { display: inline-flex; align-items: center; gap: 7px; font-size: 14px; font-weight: 700; line-height: 1; padding: 5px 9px; border-radius: 5px; white-space: nowrap; }
.c-crit { color: var(--crit); background: var(--crit-tint); }
.c-warn { color: var(--warn); background: var(--warn-tint); }
.c-info { color: var(--soft); background: var(--sheet2); }
.s-crit { color: var(--crit); }
.s-warn { color: var(--warn); }
.s-ok { color: var(--ok); }
.s-info { color: var(--soft); }
.s-need { color: var(--need); }

/* the report head */
.rhead { padding: 56px 0 36px; }
.rhead .wrap { display: flex; justify-content: space-between; align-items: flex-end; gap: 32px; }
.rhead .narrow { max-width: 860px; min-width: 0; }
.rhead .meta { color: var(--soft); margin-top: 10px; }
.acts { display: flex; gap: 10px; flex-wrap: wrap; }

/* the panel */
.panel { background: var(--sheet); border: 1.5px solid var(--line); border-radius: 12px; overflow: hidden; }
.digest { display: grid; grid-template-columns: repeat(3, minmax(90px, 150px)) minmax(220px, 1fr); }
.digest.five { grid-template-columns: repeat(4, minmax(90px, 150px)) minmax(220px, 1fr); }
.digest > div { padding: 18px 22px; }
.digest > div + div { border-left: 1px solid var(--line); }
.digest dt { font-size: 14px; color: var(--soft); white-space: nowrap; }
.digest dd { font-family: var(--mono); font-size: 32px; line-height: 1.15; margin-top: 2px; }
.digest .wide dd { font-family: var(--sans); font-size: 15px; line-height: 1.4; color: var(--soft); margin-top: 8px; }
.strip { display: grid; grid-template-columns: 4fr 4fr 4fr minmax(clamp(96px, 19vw - 72px, 170px), 2fr); gap: 0 clamp(10px, 4vw - 22px, 28px); margin: 0; padding: 18px clamp(14px, 3vw - 16px, 22px) 22px; border-top: 1px solid var(--line); }
.strip > div { min-width: 0; display: grid; grid-row: span 2; grid-template-rows: subgrid; }
.strip h3 { font-size: 14.5px; font-weight: 700; color: var(--soft); padding-bottom: 8px; }
.tiles { display: grid; grid-auto-flow: column; grid-auto-columns: 1fr; gap: 6px; }
a.tile { display: grid; gap: 10px; padding: 11px clamp(4px, 1.2vw - 4px, 11px) 12px; background: var(--sheet2); border: 1.5px solid var(--sheet2); border-radius: 8px; color: var(--ink); text-decoration: none; font-family: var(--mono); font-size: 14.5px; line-height: 1; min-width: 0; }
a.tile .g { width: 20px; height: 20px; }
a.tile > span:first-child { color: var(--ink); }
a.tile.t-crit { background: var(--crit-tint); border-color: var(--crit-tint); }
a.tile.t-warn { background: var(--warn-tint); border-color: var(--warn-tint); }
a.tile.t-ok { background: var(--ok-tint); border-color: var(--ok-tint); }
a.tile.t-need { background: transparent; border: 1.5px dashed var(--line2); }

/* where to start */
.block { padding: 56px 0 0; }
.block:last-of-type { padding-bottom: 72px; }
.steps { list-style: none; counter-reset: s; display: grid; grid-template-columns: repeat(3, 1fr); gap: 28px; margin-top: 26px; }
.steps li { counter-increment: s; border-top: 2px solid var(--ink); padding-top: 14px; min-width: 0; }
.steps li::before { content: counter(s); font-family: var(--mono); font-size: 14px; color: var(--faint); display: block; margin-bottom: 6px; }
.steps p { font-size: 15.5px; color: var(--soft); margin-top: 8px; line-height: 1.45; }
.steps .chip { margin-top: 12px; }
.cmd { display: flex; align-items: center; gap: 16px; background: var(--code-bg); color: var(--code-ink); border-radius: 8px; padding: 8px 20px; margin-top: 18px; max-width: 820px; }
.cmd pre { margin: 0; flex: 1; min-width: 0; font: 400 15.5px/1.6 var(--mono); white-space: pre-wrap; overflow-wrap: anywhere; padding: 8px 0; }
.cmd code { font: inherit; user-select: all; }
.cmd .p { color: var(--code-dim); user-select: none; }

/* findings, the switch and the two lists */
.views-head { display: flex; justify-content: space-between; align-items: center; gap: 24px; }
.seg { display: none; background: var(--sheet2); border: 1.5px solid var(--line); border-radius: 8px; padding: 3px; }
.seg label { cursor: pointer; position: relative; }
.seg input { position: absolute; opacity: 0; pointer-events: none; }
.seg span { display: block; padding: 9px 16px; border-radius: 5px; font-size: 15px; font-weight: 500; }
.seg input:checked + span { background: var(--accent); color: var(--on-accent); font-weight: 700; }
/* a transparent outline is drawn in forced-colors mode, which marks the chosen side there and
   nothing else; the focused side keeps its own ring */
.seg input:checked:not(:focus-visible) + span { outline: 2px solid transparent; outline-offset: -2px; }
.seg input:focus-visible + span { outline: 3px solid var(--accent); outline-offset: 2px; }
/* without :has() both lists show, one after the other, and there is no switch */
.view + .view { margin-top: 44px; }
@supports selector(:has(*)) {
  .seg { display: inline-flex; }
  .view { display: none; }
  .view + .view { margin-top: 0; }
  .views:has(.v-r:checked) .view-rule, .views:has(.v-t:checked) .view-tool { display: block; }
}
.more-rows { margin-top: 12px; font-size: 15px; }
.more-rows summary { cursor: pointer; font-weight: 700; color: var(--link); }
.rec { background: var(--sheet); border: 1.5px solid var(--line); border-radius: 12px; margin-top: 22px; }
.rec-head, .rec-row > summary { display: grid; grid-template-columns: 56px minmax(0, 1fr) minmax(120px, 196px) minmax(90px, 150px) 28px; gap: 0 16px; align-items: center; padding: 13px 22px; }
.rec-head { font-size: 14px; color: var(--soft); border-bottom: 2px solid var(--ink); padding-top: 16px; padding-bottom: 10px; }
.rec-row { border-bottom: 1px solid var(--line); }
.rec-row:last-child { border-bottom: 0; }
.rec-row > summary { cursor: pointer; list-style: none; }
.rec-row > summary::-webkit-details-marker { display: none; }
.rec-row .rt { font-size: 17px; font-weight: 500; line-height: 1.3; }
.rec-row .chip { justify-self: start; }
.rec-row .scope { font-size: 15px; color: var(--soft); }
.rid { font-family: var(--mono); font-size: 14px; color: var(--faint); }
.chev { width: 9px; height: 9px; border-right: 2px solid var(--faint); border-bottom: 2px solid var(--faint); transform: rotate(45deg); justify-self: center; margin-top: -4px; }
details[open] > summary .chev { transform: rotate(-135deg); margin-top: 4px; }
.rec-body { padding: 6px 22px 24px 94px; background: var(--sheet2); border-top: 1px solid var(--line); }
/* the lists do not clip their children (that would cut the focus ring), so the last open body rounds its own corners */
.rec-row:last-child .rec-body, .tool:last-child .tool-body { border-radius: 0 0 10.5px 10.5px; }
.rec-body > p { max-width: 76ch; padding-top: 14px; }
.rec-body > p.note { padding-top: 0; }
.rec-body .fix { color: var(--soft); }
.rec-body .rlink { font-size: 15px; }
.fix b { font-weight: 700; margin-right: 6px; }
.ev { width: 100%; table-layout: fixed; border-collapse: collapse; margin-top: 14px; font-size: 15px; line-height: 1.4; }
.ev th { text-align: left; font-size: 14px; font-weight: 400; color: var(--soft); padding: 6px 20px 6px 0; border-bottom: 1px solid var(--line2); }
.ev th:first-child { width: 26%; }
.ev th:nth-child(2) { width: 36%; }
.ev td { padding: 9px 20px 9px 0; border-bottom: 1px solid var(--line); vertical-align: top; }
.ev .tn { display: inline-block; margin-right: 8px; }
.names { display: flex; flex-wrap: wrap; gap: 6px 8px; margin-top: 14px; }
.names code { font-size: 14px; color: var(--ink); background: var(--sheet); border: 1px solid var(--line); border-radius: 4px; padding: 3px 7px; }
.nl, .nl li { display: contents; list-style: none; }
.names code.off { color: var(--faint); border-style: dashed; }
.tn { font-family: var(--mono); font-size: 14px; color: var(--faint); }
.tools { background: var(--sheet); border: 1.5px solid var(--line); border-radius: 12px; margin-top: 22px; }
.tool { border-bottom: 1px solid var(--line); }
.tool:last-child { border-bottom: 0; }
.tool > summary { display: grid; grid-template-columns: minmax(110px, 230px) minmax(0, 1fr) auto 28px; gap: 0 16px; align-items: center; padding: 14px 22px; cursor: pointer; list-style: none; }
.tool > summary::-webkit-details-marker { display: none; }
.tool .tn { font-size: 15px; }
.tool .tl { display: inline-flex; align-items: center; gap: 8px; font-size: 15px; color: var(--soft); }
.tool-body { padding: 4px 22px 22px min(268px, 23%); background: var(--sheet2); border-top: 1px solid var(--line); }
.finds { list-style: none; }
.finds li { padding: 16px 0; border-bottom: 1px solid var(--line); display: grid; grid-template-columns: 118px 1fr; gap: 4px 16px; }
.finds li:last-child { border-bottom: 0; padding-bottom: 0; }
.finds .chip { justify-self: start; align-self: start; }
.finds .ft { font-weight: 700; }
.finds p { grid-column: 2; font-size: 15.5px; line-height: 1.45; }
.finds p.fix { color: var(--soft); }

/* print: a closed row stays closed on paper (a print rule cannot open a details element), so the
   page prints as the reader left it; the chosen side of the switch is told by an outline, since
   a background is not printed */
@media print {
  .seg input:checked + span { color: var(--ink); background: none; }
  .seg input:checked:not(:focus-visible) + span { outline: 1.5px solid var(--ink); outline-offset: -1.5px; }
}

/* narrow screens */
@media (max-width: 640px) {
  .wrap { width: calc(100% - 40px); }
  .h1.sm { font-size: 31px; }
  .h2 { font-size: 26px; }
  .lead { font-size: 26px; }
  .rhead { padding: 32px 0 24px; }
  .rhead .wrap { flex-direction: column; align-items: flex-start; gap: 16px; }
  .digest, .digest.five { grid-template-columns: repeat(3, 1fr); }
  .digest.five { grid-template-columns: repeat(4, minmax(min-content, 1fr)); }
  .digest > div { padding: 14px; }
  .digest.five > div + div { padding: 14px 10px; }
  .digest.five > div.wide { padding: 14px; }
  .digest dd { font-size: 26px; }
  .digest > div.wide { grid-column: 1 / -1; border-left: 0; border-top: 1px solid var(--line); }
  .strip { grid-template-columns: 1fr; gap: 14px; padding: 14px; }
  .strip > div { display: block; grid-row: auto; }
  .tiles { grid-auto-flow: row; grid-template-columns: repeat(4, 1fr); }
  .block { padding: 40px 0 0; }
  .steps { grid-template-columns: 1fr; gap: 20px; }
  .views-head { flex-wrap: wrap; }
  .rec-head { display: none; }
  .rec-row > summary { display: flex; flex-wrap: wrap; gap: 8px 10px; padding: 13px 14px; }
  .rec-row .rid { flex: 0 0 30px; order: 1; }
  .rec-row .rt { flex: 1 1 calc(100% - 80px); order: 2; }
  .rec-row .chev { order: 3; flex: 0 0 9px; margin-right: 6px; }
  .rec-row .chip { order: 4; margin-left: 40px; }
  .rec-row .scope { order: 5; }
  .rec-body { padding: 4px 14px 18px; }
  .ev thead { display: none; }
  .ev tr { display: block; padding: 10px 0; border-bottom: 1px solid var(--line); }
  .ev td, .ev td:first-child { display: block; border: 0; padding: 2px 0; width: auto; }
  .tool > summary { display: flex; flex-wrap: wrap; gap: 6px 10px; padding: 13px 14px; }
  .tool .tn { flex: 1 1 calc(100% - 40px); order: 1; }
  .tool .chev { order: 2; flex: 0 0 9px; margin-right: 6px; }
  .tool .served { order: 3; flex: 1 1 100%; }
  .tool .tl { order: 4; }
  .tool-body { padding: 2px 14px 16px; }
  .finds li { grid-template-columns: 1fr; }
  .finds p { grid-column: 1; }
}
"""
