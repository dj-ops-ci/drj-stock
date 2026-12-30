#!/usr/bin/env node
/* build-stock-data.mjs
 *
 * Regenerates stock-data.json for the DRJ Stock page from its inputs.
 * No browser, no build tools, no dependencies: `node build-stock-data.mjs`.
 *
 * Inputs, all next to this script unless --dir is given:
 *   stock-meta.json        everything that is not a stock row: read clocks, sources,
 *                          section metadata and totals, the coming-soon list, the
 *                          godown split, and the precomputed OUT list.
 *   stock-rows-all.tsv     one file per section: all, ptg, jaipur, online.
 *   stock-rows-ptg.tsv
 *   stock-rows-jaipur.tsv
 *   stock-rows-online.tsv
 *
 * Row files are tab separated, one row per item+size, in the order they should
 * appear:  product <TAB> category <TAB> size <TAB> qty <TAB> price <TAB> stamp
 * Category and stamp may be empty. product and category are names, not numbers;
 * this script assigns the indices the page uses, in order of first appearance.
 *
 * Adding a product or a SKU means adding a line to a row file and running this
 * script. Nothing else changes, and index.html is never touched.
 *
 * Output: stock-data.json
 */

import { readFileSync, writeFileSync, existsSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));

function arg(name, fallback) {
  const i = process.argv.indexOf(name);
  return i > -1 && process.argv[i + 1] ? process.argv[i + 1] : fallback;
}

const dir = arg('--dir', here);
const metaPath = arg('--meta', join(dir, 'stock-meta.json'));
const outPath = arg('--out', join(dir, 'stock-data.json'));
if (!existsSync(metaPath)) {
  console.error(`No metadata at ${metaPath}. Pass --meta <file> or --dir <directory>.`);
  process.exit(1);
}

const meta = JSON.parse(readFileSync(metaPath, 'utf8'));

/* Every section the page has, in the order the metadata lists them, so a new tab
   (a new godown, a movers view) only needs its own stock-rows-<section>.tsv. */
const sections = Object.keys(meta.sections || {});

/* Index maps, filled in order of first appearance so the page's numbers are stable. */
const products = [];
const productIndex = new Map();
const categories = [];
const categoryIndex = new Map();

function productId(name) {
  if (!productIndex.has(name)) {
    productIndex.set(name, products.length);
    products.push(name);
  }
  return productIndex.get(name);
}

function categoryId(name) {
  if (!name) return '';
  if (!categoryIndex.has(name)) {
    categoryIndex.set(name, categories.length);
    categories.push(name);
  }
  return String(categoryIndex.get(name));
}

function readRows(section) {
  const file = join(dir, `stock-rows-${section}.tsv`);
  if (!existsSync(file)) return null;
  const lines = readFileSync(file, 'utf8').split('\n').filter((line) => line.length > 0 && line.trim() !== '');
  const encoded = [];
  const stats = { rows: 0, units: 0, sale: 0, zero: 0, noSize: 0 };
  lines.forEach((line, n) => {
    const p = line.split('\t');
    if (p.length < 5) {
      console.error(`stock-rows-${section}.tsv line ${n + 1}: expected at least 5 tab-separated fields, found ${p.length}.`);
      process.exit(1);
    }
    const [product, category, size, qtyRaw, priceRaw, stamp = ''] = p;
    /* Columns 7 to 11 are optional: the SKU code, then the four Logic godown figures
       for that SKU. Only the online row file carries them; a row without a match
       leaves the four empty and the page shows its elsewhere count instead. */
    const sku = (p[6] || '').trim();
    const figures = [0, 1, 2, 3].map((i) => String(p[7 + i] == null ? '' : p[7 + i]).trim());
    /* Column 12 is the row's online pieces, for All godowns only: Unicommerce's own
       count for the listing this product maps to. Empty when the product has no
       matched listing or the listing does not carry this size. */
    const online = String(p[11] == null ? '' : p[11]).trim();
    if (online !== '' && !Number.isFinite(Number(online))) {
      console.error(`stock-rows-${section}.tsv line ${n + 1}: the online figure must be a number or empty, found ${online}`);
      process.exit(1);
    }
    if (figures.some((v) => v !== '' && !Number.isFinite(Number(v)))) {
      console.error(`stock-rows-${section}.tsv line ${n + 1}: the godown figures must be numbers or empty, found ${figures.join(',')}`);
      process.exit(1);
    }
    if (figures.some((v) => v !== '') && figures.some((v) => v === '')) {
      console.error(`stock-rows-${section}.tsv line ${n + 1}: all four godown figures or none, found ${figures.join(',')}`);
      process.exit(1);
    }
    const qty = Number(qtyRaw);
    const price = Number(priceRaw);
    if (!product) {
      console.error(`stock-rows-${section}.tsv line ${n + 1}: product is required.`);
      process.exit(1);
    }
    if (!Number.isFinite(qty) || !Number.isFinite(price)) {
      console.error(`stock-rows-${section}.tsv line ${n + 1}: qty "${qtyRaw}" and price "${priceRaw}" must be numbers.`);
      process.exit(1);
    }
    encoded.push([productId(product), categoryId(category), size, qty, price, stamp, sku, ...figures, online].join('\t'));
    stats.rows += 1;
    stats.units += qty;
    stats.sale += qty * price;
    if (qty <= 0) stats.zero += 1;
    if (!size) stats.noSize += 1;
  });
  return { raw: encoded.join('\n'), stats };
}

const rawRows = {};
const report = [];
for (const section of sections) {
  const got = readRows(section);
  if (!got) continue;
  rawRows[section] = got.raw;
  const declared = meta.sections?.[section]?.totals || {};
  const checks = [];
  if (declared.rows != null && declared.rows !== got.stats.rows) {
    checks.push(`rows ${declared.rows} in meta vs ${got.stats.rows} in the file`);
  }
  if (declared.units != null && declared.units !== got.stats.units) {
    checks.push(`units ${declared.units} in meta vs ${got.stats.units} in the file`);
  }
  if (declared.valueSale != null && Math.abs(declared.valueSale - got.stats.sale) > 0) {
    checks.push(`valueSale ${declared.valueSale} in meta vs ${got.stats.sale} from qty x price`);
  }
  report.push({ section, ...got.stats, checks });
}

if (Object.keys(rawRows).length === 0) {
  console.error(`No stock-rows-*.tsv files found in ${dir}.`);
  process.exit(1);
}

/* Totals that are structural are recomputed; the money figures come from the
   source reports and are carried in meta, so a rounding difference upstream is
   never silently replaced by our own arithmetic. */
for (const section of Object.keys(rawRows)) {
  const meta_section = meta.sections?.[section];
  if (!meta_section) continue;
  const got = report.find((r) => r.section === section);
  meta_section.totals = { ...(meta_section.totals || {}), rows: got.rows, units: got.units };
}

/* The build's own clock. The page compares it to decide whether the published
   data file is newer than what it is showing, so it must change on every build. */
meta.builtAt = new Date().toISOString();

const data = { products, categories, rawRows, base: meta };
writeFileSync(outPath, JSON.stringify(data));

const out = meta.out || {};
console.log(`Wrote ${outPath}`);
for (const r of report) {
  console.log(`  ${r.section}: ${r.rows} rows, ${r.units} pieces, ${r.zero} at zero or less${r.noSize ? `, ${r.noSize} with no size named` : ''}`);
  for (const c of r.checks) console.log(`    note: ${c}`);
}
console.log(`  ${products.length} products, ${categories.length} categories`);
if (out.count != null) {
  const listed = Array.isArray(out.rows) ? out.rows.length : 0;
  console.log(`  OUT: ${out.count} SKUs in stock-meta.json (${listed} rows listed)`);
  if (out.count !== listed) console.log('    note: out.count and out.rows disagree in stock-meta.json');
}
