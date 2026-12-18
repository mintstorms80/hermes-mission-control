// Deep-link helper tests — extracts readDeepLink/navigateTo from index.html (plan Step 3.1)
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const html = fs.readFileSync('index.html', 'utf8');
const m = html.match(/const TAB_FALLBACK[\s\S]*?function readDeepLink\(hash\) \{[\s\S]*?\n\}/);
assert(m, 'RED: TAB_FALLBACK/LINK_TABS/navigateTo/readDeepLink helpers missing from index.html');

// The tab list is parsed from the SAME source of truth the page uses: the DOM.
const tabsBlock = html.match(/id="tabs"[\s\S]*?<\/div>/);
assert(tabsBlock, 'RED: #tabs block missing from index.html');
const domTabs = [...tabsBlock[0].matchAll(/data-t="([a-z0-9_]+)"/g)].map(x => x[1]);
assert(domTabs.length >= 11, 'RED: no tab buttons parsed');

// Minimal DOM stub: LINK_TABS is built from querySelectorAll('#tabs .tab[data-t]').
const fakeTabs = domTabs.map(t => ({ dataset: { t } }));
const ctx = {
  location: new URL('http://127.0.0.1/'), URLSearchParams, console,
  document: { querySelectorAll: sel => (/^#tabs\b/.test(sel) ? fakeTabs : []) },
};
vm.createContext(ctx);
vm.runInContext(m[0], ctx);

const { navigateTo, readDeepLink } = ctx;
// Top-level const is a lexical binding, not a property on the VM global.
const linkTabs = vm.runInContext('LINK_TABS', ctx);

// promptor (new module) is a first-class tab
assert(linkTabs.has('promptor'), 'promptor missing from LINK_TABS');

/* The dead-tab guard. LINK_TABS is DERIVED from #tabs now, so a button can no
   longer fall outside it; the checks below keep that true if a hand-written list
   ever comes back. A tab present in the DOM but missing from LINK_TABS is a DEAD
   tab: the #tabs click handler calls navigateTo() BEFORE it toggles .panel/.on,
   so the click throws and the panel never shows (paid for: 'system' on
   2026-09-22 — the tab looked empty and unclickable). */
assert.strictEqual(linkTabs.size, domTabs.length,
  'LINK_TABS (' + linkTabs.size + ') != #tabs buttons (' + domTabs.length + ')');
for (const t of domTabs) {
  assert(linkTabs.has(t), 'tab "' + t + '" is in #tabs but NOT in LINK_TABS -> navigateTo() throws Unknown tab');
  ctx.location.hash = '';
  assert.doesNotThrow(() => navigateTo(t), 'navigateTo("' + t + '") threw a dead-tab error');
}

// basic round trip
ctx.location.hash = '';
navigateTo('studio', { run: 'abc123' });
assert.strictEqual(ctx.location.hash, '#studio?run=abc123');
const link = readDeepLink('#studio?run=abc123');
assert.strictEqual(link.tab, 'studio');
assert.strictEqual(link.params.get('run'), 'abc123');
assert.strictEqual(link.invalid, false);

// encoded id round trip
navigateTo('library', { artifact: 'a/b c&d=e' });
const lib = readDeepLink(ctx.location.hash);
assert.strictEqual(lib.params.get('artifact'), 'a/b c&d=e');

// invalid tab -> overview + flagged, no throw
const bad = readDeepLink('#nonexistent?x=1');
assert.strictEqual(bad.tab, 'overview');
assert.strictEqual(bad.invalid, true);

// empty hash
assert.strictEqual(readDeepLink('').tab, 'overview');
assert.strictEqual(readDeepLink('').invalid, false);

// navigateTo rejects unknown tab
assert.throws(() => navigateTo('nope'));

// empty DOM -> the fallback list keeps deep links alive
const ctx2 = {
  location: new URL('http://127.0.0.1/'), URLSearchParams, console,
  document: { querySelectorAll: () => [] },
};
vm.createContext(ctx2);
vm.runInContext(m[0], ctx2);
assert(vm.runInContext('LINK_TABS', ctx2).size >= 11, 'fallback tab list did not apply on an empty DOM');

console.log('UI LINKS OK');
