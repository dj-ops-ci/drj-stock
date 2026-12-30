#!/usr/bin/env node
/* build-page.mjs
 *
 * Turns a self-contained DRJ Stock build (one index.html with the stock data
 * compiled into the app bundle) into the split, installable version:
 *
 *   index.html        app shell only: it fetches stock-data.json, then boots
 *   stock-data.json   the data the page renders
 *   stock-meta.json   the non-row inputs for build-stock-data.mjs
 *   stock-rows-*.tsv  the row inputs for build-stock-data.mjs, one per section
 *
 * It also makes sure the page carries the web app manifest link, the icon and
 * Apple meta tags, and the service worker registration. Running it twice is
 * harmless: a page that is already split is left alone.
 *
 * Usage: node build-page.mjs [path/to/index.html]
 * Then, from then on: node build-stock-data.mjs
 */

import { readFileSync, writeFileSync, existsSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const pagePath = resolve(process.argv[2] || join(here, 'index.html'));
const dir = dirname(pagePath);

let page = readFileSync(pagePath, 'utf8');

const bundleTag = /(<script type="text\/plain" id="app-bundle">)([\s\S]*?)(<\/script>)/;
const match = page.match(bundleTag);
if (!match) {
  console.error(`No app-bundle script tag in ${pagePath}. Is this a DRJ Stock build?`);
  process.exit(1);
}

let bundle = Buffer.from(match[2].trim(), 'base64').toString('utf8');

if (bundle.includes('__DRJ_STOCK_DATA__')) {
  console.log(`${pagePath} is already split; nothing to do.`);
  process.exit(0);
}

function grab(startMarker, endMarker) {
  const i = bundle.indexOf(startMarker);
  if (i < 0) throw new Error(`missing "${startMarker}" in the bundle`);
  const j = bundle.indexOf(endMarker, i);
  if (j < 0) throw new Error(`missing "${endMarker}" after "${startMarker}" in the bundle`);
  return { start: i, end: j };
}

function value(span) {
  let expr = bundle.slice(span.start, span.end);
  const eq = expr.indexOf('=');
  if (eq >= 0) expr = expr.slice(eq + 1);
  return new Function('return (' + expr + ');')();
}

const spans = {
  products: grab('var PRODUCTS = ', ';\n'),
  categories: grab('var CATEGORIES = ', ';\n'),
  rawRows: grab('var RAW_ROWS = ', ';\n  function stamp'),
  base: grab('var BASE = ', ';\n  var DATA = {')
};

const products = value(spans.products);
const categories = value(spans.categories);
const rawRows = value(spans.rawRows);
const base = value(spans.base);

/* 1. stock-data.json: exactly what the page fetches. */
writeFileSync(join(dir, 'stock-data.json'), JSON.stringify({ products, categories, rawRows, base }));

/* 2. stock-meta.json and the row files: the inputs build-stock-data.mjs reads. */
const metaSections = {};
for (const key of Object.keys(base.sections)) {
  const copy = { ...base.sections[key] };
  delete copy.rows;
  metaSections[key] = copy;
}
/* Everything the page needs that is not a row travels through untouched, so a new
   block added upstream (the movers views, a new OUT grouping) is carried without
   this script having to know about it. */
const meta = { ...base, sections: metaSections };
writeFileSync(join(dir, 'stock-meta.json'), JSON.stringify(meta, null, 1));

for (const key of Object.keys(rawRows)) {
  const lines = String(rawRows[key] || '').split('\n').filter((line) => line.length);
  const tsv = lines.map((line) => {
    const p = line.split('\t');
    const product = products[Number(p[0])];
    const category = p[1] !== '' && p[1] != null ? categories[Number(p[1])] : '';
    return [product, category, p[2], p[3], p[4], p[5] || ''].join('\t');
  });
  writeFileSync(join(dir, `stock-rows-${key}.tsv`), tsv.join('\n') + '\n');
  console.log(`stock-rows-${key}.tsv: ${lines.length} rows`);
}

/* 3. The bundle reads the data from the page instead of carrying it. */
const replacements = [
  [spans.products, 'var PRODUCTS = window.__DRJ_STOCK_DATA__.products;'],
  [spans.categories, 'var CATEGORIES = window.__DRJ_STOCK_DATA__.categories;'],
  [spans.rawRows, 'var RAW_ROWS = window.__DRJ_STOCK_DATA__.rawRows;'],
  [spans.base, 'var BASE = window.__DRJ_STOCK_DATA__.base;']
].sort((a, b) => b[0].start - a[0].start);

for (const [span, text] of replacements) {
  bundle = bundle.slice(0, span.start) + text + bundle.slice(span.end);
}

const encoded = Buffer.from(bundle, 'utf8').toString('base64');
page = page.slice(0, match.index) + match[1] + encoded + match[3] + page.slice(match.index + match[0].length);

/* 4. Head tags, once. */
if (!page.includes('rel="manifest"')) {
  const headTags = [
    '<link rel="manifest" href="manifest.webmanifest">',
    '<meta name="theme-color" content="#131c33">',
    '<link rel="icon" type="image/png" sizes="192x192" href="icon-192.png">',
    '<link rel="apple-touch-icon" href="apple-touch-icon.png">',
    '<meta name="application-name" content="DRJ Stock">',
    '<meta name="apple-mobile-web-app-capable" content="yes">',
    '<meta name="mobile-web-app-capable" content="yes">',
    '<meta name="apple-mobile-web-app-status-bar-style" content="default">',
    '<meta name="apple-mobile-web-app-title" content="DRJ Stock">',
    ''
  ].join('\n');
  const title = page.indexOf('<title>DRJ Stock</title>');
  if (title < 0) throw new Error('no <title>DRJ Stock</title> to anchor the head tags to');
  const after = page.indexOf('\n', title) + 1;
  page = page.slice(0, after) + headTags + page.slice(after);
}

/* 5. Boot: fetch the data, then run the bundle. No cached or baked fallback. */
const boot = `<script>
(function () {
    function boot() {
        var encoded = document.getElementById('app-bundle').textContent.trim();
        var binary = atob(encoded);
        var bytes = new Uint8Array(binary.length);
        for (var i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
        var url = URL.createObjectURL(new Blob([bytes], { type: 'text/javascript' }));
        var script = document.createElement('script');
        script.src = url;
        script.onload = function () { URL.revokeObjectURL(url); };
        document.body.appendChild(script);
    }
    fetch('stock-data.json', { cache: 'no-store' })
        .then(function (response) {
            if (!response.ok) throw new Error('stock-data.json ' + response.status);
            return response.json();
        })
        .then(function (data) {
            window.__DRJ_STOCK_DATA__ = data;
            boot();
        })
        .catch(function () {
            var root = document.getElementById('root');
            if (root) root.setAttribute('data-stock-data', 'unavailable');
        });
})();
</script>`;

const scripts = [...page.matchAll(/<script>([\s\S]*?)<\/script>/g)];
const bootScript = scripts.find((m) => m[1].includes("getElementById('app-bundle')"));
if (!bootScript) throw new Error('no bundle bootstrap script found');
page = page.slice(0, bootScript.index) + boot + page.slice(bootScript.index + bootScript[0].length);

/* 6. Service worker registration, once. */
if (!page.includes("register('sw.js')")) {
  const registration = `<script>
(function () {
    if (!('serviceWorker' in navigator)) return;
    window.addEventListener('load', function () {
        navigator.serviceWorker.register('sw.js').catch(function () {});
    });
})();
</script>
</body>`;
  page = page.replace('</body>', registration);
}

writeFileSync(pagePath, page);
console.log(`Wrote ${pagePath} (${Buffer.byteLength(page)} bytes) and stock-data.json.`);
