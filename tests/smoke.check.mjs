// Smoke checks for the todo app — run: node tests/smoke.check.mjs
// Zero dependencies. Exits non-zero if any check fails. CI runs this on
// every PR; a red run blocks merge. Add a check here for every new
// acceptance criterion that CAN be checked statically or by parsing.
import { readFileSync, existsSync } from 'node:fs';
import vm from 'node:vm';

let fails = 0;
const ok = (cond, label) => {
  console.log((cond ? 'PASS' : 'FAIL') + '  ' + label);
  if (!cond) fails++;
};

// 1. Required files exist
for (const f of ['index.html', 'manifest.json', 'sw.js']) ok(existsSync(f), `${f} exists`);

// 2. Inline JS in index.html parses
const html = readFileSync('index.html', 'utf8');
const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]);
ok(scripts.length >= 1, 'index.html has an inline script');
for (const [i, s] of scripts.entries()) {
  try { new vm.Script(s); ok(true, `inline script ${i + 1} parses`); }
  catch (e) { ok(false, `inline script ${i + 1} parses (${e.message})`); }
}

// 3. XSS guardrails: esc() helper exists; no eval / document.write;
//    no external scripts (nothing loaded from outside this repo)
ok(/function esc\(/.test(html), 'esc() helper is defined');
ok(!/\beval\(/.test(html), 'no eval() anywhere');
ok(!/document\.write\(/.test(html), 'no document.write()');
ok(!/<script[^>]+src=["']https?:/i.test(html), 'no external <script src>');

// 4. manifest.json is valid and installable-shaped
try {
  const m = JSON.parse(readFileSync('manifest.json', 'utf8'));
  ok(!!m.name, 'manifest has a name');
  ok(Array.isArray(m.icons) && m.icons.length >= 1, 'manifest has icons');
  ok(!!m.start_url, 'manifest has start_url');
  ok(m.display === 'standalone', 'manifest display is standalone');
} catch (e) { ok(false, `manifest.json parses (${e.message})`); }

// 5. Service worker parses and declares a cache version
const sw = readFileSync('sw.js', 'utf8');
try { new vm.Script(sw); ok(true, 'sw.js parses'); } catch (e) { ok(false, `sw.js parses (${e.message})`); }
ok(/CACHE/.test(sw) && /v\d+/.test(sw), 'sw.js declares a versioned cache name (bump it every release)');


// 6. Top panel follows the theme (REQ-1 / DES-1): light header is light,
//    dark header unchanged, and no literal colors in the header rules
const rootBlock = (html.match(/:root\s*{([^}]*)}/) || [])[1] || '';
const darkBlock = (html.match(/body\.dark\s*{([^}]*)}/) || [])[1] || '';
const headVar = (block) => ((block.match(/--head:\s*(#[0-9a-fA-F]+)/) || [])[1] || '').toLowerCase();
ok(headVar(rootBlock) === '#fffdf5', 'light theme --head is #fffdf5 (champagne panel)');
ok(headVar(darkBlock) === '#121f45', 'dark theme --head is #121f45 (navy++ panel)');
const headerRule = (html.match(/header\s*{([^}]*)}/) || [])[1] || '';
ok(/background:\s*var\(--head\)/.test(headerRule) && /color:\s*var\(--head-text\)/.test(headerRule), 'header uses var(--head) and var(--head-text)');
const headerBtnRule = (html.match(/header button\s*{([^}]*)}/) || [])[1] || '';
ok(/var\(--head-btn\)/.test(headerBtnRule) && !/#[0-9a-fA-F]{3,6}/.test(headerBtnRule), 'header buttons use theme variables, no literal colors');


// 7. Theme palettes (REQ-2 / DES-2, dark superseded by REQ-5 / DES-5): champagne light, navy++ dark
const varOf = (block, name) => ((block.match(new RegExp(name + ':\\s*(#[0-9a-fA-F]+)')) || [])[1] || '').toLowerCase();
ok(varOf(rootBlock, '--bg') === '#fbf3d9', 'light --bg is champagne #fbf3d9');
ok(varOf(rootBlock, '--accent') === '#b45309', 'light --accent is amber #b45309');
ok(varOf(darkBlock, '--bg') === '#03061a', 'dark --bg is navy++ #03061a');
ok(varOf(darkBlock, '--accent') === '#4f8ff7', 'dark --accent is bright azure #4f8ff7');
ok(/\.add-row button\s*{[^}]*background:\s*var\(--accent\)/.test(html), 'Add button uses var(--accent)');
ok(!/\.task\.selected\s*{/.test(html), 'selected row carries no highlight styling (removed at Abhi request)');


// 8. Sticky action bar (REQ-3 / DES-3, experiment)
ok(html.includes('class="action-bar"'), 'detail template renders an action bar');
ok(html.indexOf('id="delTaskBtn"') > html.indexOf('class="action-bar"'), 'Delete button sits inside the action bar');
ok(/\.action-bar\s*{[^}]*position:\s*sticky/.test(html), 'action bar is sticky');
ok(/\.danger\s*{[^}]*background:\s*var\(--danger-hover\)/.test(html), 'Delete uses the theme danger tint');
ok(!html.includes('#fecaca'), 'no hard-coded pink border remains');


// 9. Layout system (REQ-4 / DES-4, experiment)
const cssText = (html.match(/<style>([\s\S]*?)<\/style>/) || [])[1] || '';
ok(!/font-size:\s*[\d.]+px/.test(cssText), 'no px font sizes (rem type scale)');
ok(!cssText.includes('#9ca3af'), 'no hard-coded grey #9ca3af remains');
const ruleOf = sel => (cssText.match(new RegExp(sel.replace(/[.*]/g, m => '\\' + m) + '\\s*{([^}]*)')) || [])[1] || '';
ok(/padding:\s*\.5rem \.75rem/.test(ruleOf('.task')) && /padding:\s*\.5rem \.75rem/.test(ruleOf('.sub')), 'task and subtask rows share compact padding');
ok(/border-radius:\s*0/.test(ruleOf('.task')) && /border-radius:\s*0/.test(ruleOf('.sub')), 'task and subtask rows are flat (no card radius)');
ok((rootBlock.match(/--chip-today-bg/g) || []).length === 1 && (darkBlock.match(/--chip-today-bg/g) || []).length === 1, 'due chips are themed in both themes');
ok(/\.sub\.drag-over\s*{[^}]*var\(--drag-sub\)/.test(cssText), 'subtask drag indicator uses its own color var(--drag-sub)');
ok(varOf(rootBlock, '--drag-sub') === '#0f766e' && varOf(darkBlock, '--drag-sub') === '#2dd4bf', 'drag-sub is teal in both themes');


// 10. Dark contrast + edit icon flip (REQ-5 / DES-5, experiment)
ok(varOf(darkBlock, '--border') === '#354b8f', 'dark --border is lifted navy #354b8f');
ok(varOf(darkBlock, '--panel') === '#121f45', 'dark --panel is #121f45');
ok(varOf(darkBlock, '--hover') === '#1e3268', 'dark --hover is #1e3268');
ok(/\.icon-btn\.edit\s*{[^}]*transform:\s*scaleX\(-1\)/.test(html), 'edit pencil is laterally inverted (scaleX(-1))');
ok(html.includes('class="flip-x">✎'), 'hint pencil glyph is flipped too');

// 11. Wunderlist-flavor compact flat rows + round checkbox (REQ-6 / DES-6, experiment)
ok(/border-bottom:\s*1px solid var\(--border\)/.test(ruleOf('.task')), 'task rows use a hairline divider, not a card border');
ok(/border-bottom:\s*1px solid var\(--border\)/.test(ruleOf('.sub')), 'subtask rows use a hairline divider, not a card border');
ok(!cssText.includes('inset 3px 0 0 var(--accent)'), 'no left accent bar on the selected row');
ok(/input\[type="checkbox"\]\s*{[^}]*appearance:\s*none[^}]*border-radius:\s*50%/.test(cssText), 'checkbox is custom-styled round');
ok(/input\[type="checkbox"\]:checked::after\s*{[^}]*clip-path/.test(cssText), 'checked checkbox draws a check mark');


// 12. Detail measure: capped, centered content column (REQ-7 / DES-7, experiment)
ok(/#detailContent\s*{[^}]*max-width:\s*46rem/.test(cssText), 'detail content is capped at 46rem');
ok(/#detailContent\s*{[^}]*margin-inline:\s*auto/.test(cssText), 'detail content is centered');
ok(/\.action-bar\s*{[^}]*margin:\s*1rem 0 -1rem/.test(cssText), 'action bar is flush with the content column, not the pane');


// 13. Draggable divider (REQ-8 / DES-8, experiment)
ok(html.includes('id="splitter"'), 'splitter element exists between the panes');
ok(/\.splitter\s*{[^}]*cursor:\s*col-resize/.test(cssText), 'splitter is a col-resize drag handle');
ok(/\.splitter\s*{[^}]*display:\s*none/.test(cssText), 'splitter is hidden on mobile');
ok(html.includes('LIST_MIN=288') && html.includes('LIST_MAX=640'), 'list width is bounded (288..640px)');
ok(html.includes('state.listW'), 'list width is remembered in state');


// 14. Themed pane scrollbars (REQ-9 / DES-9, experiment)
ok(varOf(rootBlock, '--scroll-thumb') === '#e0d3a8' && varOf(darkBlock, '--scroll-thumb') === '#26386e', 'scroll thumb color is themed in both themes');
ok(/\.panel::-webkit-scrollbar-thumb\s*{[^}]*var\(--scroll-thumb\)/.test(cssText), 'webkit scrollbar thumb uses the theme color');
ok(/\.panel\s*{[^}]*scrollbar-color:\s*var\(--scroll-thumb\)/.test(cssText), 'Firefox scrollbar color uses the theme color');


// 15. Scrollbar widens on hover / drag (REQ-9 amendment, DES-9)
ok(/\.panel\s*{[^}]*scrollbar-gutter:\s*stable/.test(cssText), 'scrollbar gutter is reserved (no layout shift)');
ok(/\.panel::-webkit-scrollbar\s*{[^}]*width:\s*14px/.test(cssText), 'scrollbar gutter is 14px');
ok(/\.panel::-webkit-scrollbar-thumb\s*{[^}]*border:\s*1px/.test(cssText), 'thumb is wide at rest (no hover widening)');
ok(!/\.panel:hover::-webkit-scrollbar-thumb/.test(cssText), 'no hover geometry change (Blink does not repaint it reliably)');


// 16. Pin to top (REQ-10 / DES-10)
ok(html.includes('t.pinned=!!t.pinned'), 'normalize defaults pinned to false');
ok(html.includes('pinRank'), 'render sorts pinned tasks first');
ok(html.includes('icon-btn pin'), 'each task row has a pin button');
ok(/\.icon-btn\.pin\.on\s*{[^}]*opacity:\s*1/.test(cssText), 'pinned state is visually distinct');
ok(html.includes("t.pinned=!t.pinned"), 'pin button toggles and saves');


// 17. Collapsible list controls (REQ-11 / DES-11, amended: freeze reverted)
ok(!/#taskList\s*{[^}]*overflow-y/.test(cssText), 'freeze reverted: the panel scrolls as one block again');
ok(html.includes('id="controlsToggle"'), 'controls collapse toggle exists');
ok(/\.left\.collapsed \.add-row/.test(cssText), 'collapsed state hides the add row too');
ok(/\.left\.collapsed \.search/.test(cssText), 'collapsed state hides search and filters');
ok(html.includes('state.controlsCollapsed'), 'collapsed state is remembered');


// 18. Completion settle: done sinks, open rises, animated (REQ-12 / DES-12)
ok(html.includes('t.pinned?2:3'), 'completed unpinned tasks sort below open ones');
ok(html.includes('[...t.subtasks].sort((a,b)=>(a.done?1:0)-(b.done?1:0) ||'), 'completed subtasks sort below open ones');
ok(html.includes('function flipSettle'), 'FLIP settle animation exists');
ok(html.includes("matchMedia('(prefers-reduced-motion: reduce)')"), 'reduced-motion users get no animation');
ok(html.includes('el.dataset.id=t.id') && html.includes('el.dataset.id=s.id'), 'rows carry ids for position tracking');


// 19. Header tidy: no Clear completed, one-line buttons (REQ-13 / DES-13)
ok(!html.includes('clearDoneBtn'), 'Clear completed button is gone (returns later as Archive)');
ok(/header\s*{[^}]*flex-wrap:\s*nowrap/.test(cssText), 'header never wraps to two lines');
ok(/header \.actions\s*{[^}]*flex-wrap:\s*nowrap/.test(cssText), 'header buttons stay on one line');


// 20. Mobile header keeps its safe-area top padding (REQ-13 fix)
ok(/header\s*{[^}]*padding-top:\s*calc\(\.75rem \+ env\(safe-area-inset-top\)\)/.test(cssText), 'compact mobile header still clears the notch / Dynamic Island');


// 21. Swipe-right back on mobile detail (REQ-14 / DES-14)
ok(html.includes("addEventListener('touchstart'"), 'detail view tracks touch for swipe-back');
ok(html.includes('dx>70'), 'swipe must travel 70px to go back');
ok(html.includes("classList.remove('show-detail')"), 'a full swipe returns to the list');


// 22. High-priority bubbling (REQ-15 / DES-15, Abhi's call over the default advice)
ok(html.includes("s.priority=s.priority||'med'"), 'subtasks gain a priority, default med');
ok(html.includes(": w[a.priority]-w[b.priority];"), 'manual task order bubbles high priority within each group');
ok(html.includes("({high:0,med:1,low:2}[a.priority]"), 'subtask order bubbles high priority among open subtasks');
ok(html.includes("s.priority==='high' ? 'med'"), 'subtask priority dot cycles high-med-low on tap');


// 23. Detail view: collapse date + priority + notes (REQ-16 / DES-16)
ok(html.includes('id="detailToggle"'), 'title line carries the collapse arrow at its end');
ok(cssText.includes('#detailContent.meta-collapsed .fields'), 'collapsed state hides due date + priority');
ok(cssText.includes('#detailContent.meta-collapsed #notesInput'), 'collapsed state hides the notes');
ok(html.includes('state.detailCollapsed=!state.detailCollapsed'), 'the collapse choice persists in state');


// 24. Regression pin: the collapse toggle must sit after const detail exists
ok((html.match(/detail\.classList\.toggle\('meta-collapsed'/g)||[]).length===1, 'collapse toggle applied exactly once');
ok(html.indexOf("detail.classList.toggle('meta-collapsed'") > html.indexOf("const detail=document.getElementById('detailContent')"), 'collapse toggle runs after the detail element exists');


// 25. Dark mode declares its color scheme (REQ-13 follow-up, found 2026-12-02)
ok(cssText.includes('body.dark { color-scheme:dark;'), 'dark theme declares color-scheme so native dropdown arrows render light');


// 26. Projects, phase 1 of V3 (REQ-17 / DES-17)
ok(html.includes('id="projectSel"'), 'list pane has the project switcher');
ok(html.includes("t.projectId=t.projectId||null"), 'tasks carry a projectId, default Inbox');
ok(html.includes("scNow==='inbox'?!t.projectId:t.projectId===scNow"), 'the list filters by the selected project');
ok(html.includes('id="projSel"'), 'detail pane can move a task between projects');
ok(html.includes('Its tasks move to Inbox'), 'deleting a project rehomes its tasks to Inbox');
ok(html.includes('state.projects.push(p)'), 'new projects can be created');


// 27. Views: Today + Upcoming (REQ-18 / DES-18, V3 phase 2)
ok(html.includes('id="viewSel"'), 'a View selector sits beside Sort');
ok(html.includes("vm==='today'"), 'Today view shows overdue + due-today, active only');
ok(html.includes("vm==='upcoming'"), 'Upcoming view covers the next 7 days');
ok(html.includes('group-head'), 'Upcoming groups tasks under date headers');
ok(html.includes('state.viewMode=e.target.value'), 'the chosen view persists');


// 28. Pin icon reverted to production; selected-row highlight removed (Abhi, 2026-12-03)
ok(html.includes('>📌</button>'), 'the pin is the production emoji pin');
ok(cssText.includes('.icon-btn.pin { opacity:.35; filter:grayscale(1); }'), 'unpinned pin uses the production faint treatment');
ok(cssText.includes('body.dark .icon-btn.pin { opacity:.65; filter:grayscale(.35); }'), 'dark mode keeps the production pin lift');
ok(cssText.includes('body.dark .icon-btn.pin.on { opacity:1; filter:none; }'), 'dark mode pinned pin is fully bright (the dark rule must not outrank .on)');
ok(!html.includes('PIN_SVGS') && !html.includes('pin-opt'), 'the SVG pin experiment and its picker are gone');
ok(!/\.task\.selected\s*{/.test(cssText), 'no selected-row highlight rule remains');

// 29. Prominent back bar on small screens (REQ-19)
ok(html.includes('stroke-width="3.2"'), 'the back arrow is a thick-stroked SVG, not the skinny glyph');
ok(!html.includes('>← Back to tasks<'), 'the plain-text back button is gone');
ok(cssText.includes('.back { display:flex; align-items:center; gap:.5rem; width:100%; min-height:2.75rem'), 'on small screens the back control is a full-width bar above the title');


// 30. Disclaimer gate: 18+ / educational-homelab liability (2026-12-24)
ok(html.includes('id="disclaimerGate"'), 'disclaimer gate overlay exists');
ok(html.includes('Before you enter'), 'disclaimer gate heading is present');
ok(html.includes("OK \u2014 I'm 18 or older, enter"), 'disclaimer gate button is present');
ok(html.includes('todo_disclaimer_ok'), 'disclaimer acceptance is remembered in localStorage');
ok(html.includes('personal homelab project, built for educational and experimental purposes only'), 'disclaimer body text is present');
ok(html.includes('You use it entirely at your own risk.'), 'disclaimer risk text is present');


// 31. Urgent highlight (REQ-21): red ! button left of the pin
ok(html.includes('t.urgent=!!t.urgent'), 'normalize backfills the urgent flag so it persists in saved state');
ok(html.includes('<button class="icon-btn urgent-btn'), 'each row renders an urgent button');
ok(html.indexOf('<button class="icon-btn urgent-btn') < html.indexOf('<button class="icon-btn pin'), 'the urgent button sits immediately left of the pin button');
ok(cssText.includes('.icon-btn.urgent-btn { color:#dc2626; font-weight:800; font-size:1rem; opacity:.45; }'), 'the urgent button is red and faint until set');
ok(cssText.includes('.icon-btn.urgent-btn.on { opacity:1; background:#dc2626; color:#fff;'), 'a set urgent button flips to a filled-red active state');
ok(cssText.includes('.task.urgent .title { color:#dc2626; font-weight:800; font-size:1.35em; }'), 'an urgent task title is bold red at 1.35x');
ok(html.includes("t.urgent=!t.urgent; save(); render();"), 'toggling urgent saves and re-renders');

// 32. Active-first ordering (REQ-23): every active task ranks
// above every completed one; pins order within each side.
ok(html.includes('const pinRank=t=>t.done?(t.pinned?2:3):(t.pinned?0:1);'), 'pinRank ranks active (pinned 0, unpinned 1) above done (pinned 2, unpinned 3)');
ok(html.includes('t.doneAt=t.doneAt||0'), 'normalize backfills the completion timestamp');
ok(html.includes('t.doneAt=t.done?Date.now():0'), 'checking a task stamps its completion time and unchecking clears it');
ok(html.includes('(a.done&&b.done ? (b.doneAt||0)-(a.doneAt||0) : 0)'), 'within the done subset the most recently completed task sorts first');

console.log(fails ? `\n${fails} check(s) FAILED` : '\nAll smoke checks passed');
process.exit(fails ? 1 : 0);
