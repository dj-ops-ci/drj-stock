#!/usr/bin/env python3
"""map-online.py

Turns a Unicommerce inventory snapshot into the page's online row file, with each
row's Logic godown split attached where the SKU code identifies exactly one Logic
product and size.

    python3 map-online.py --grid uc_inventory_snapshot.csv \
        --logic stock-rows-all.tsv --split stock-data.json \
        --out stock-rows-online.tsv [--map sku=SKU Code,name=Product Name,size=Size,qty=Inventory,price=Price,updated=Updated At]

What it does
------------
1. Reads the grid, one row per SKU: its SKU code, listing name, size, pieces,
   price and updated stamp.
2. Derives the Logic style stem from the SKU code, never from the listing name:
   strip trailing size tokens (S, M, L, XL, XXL, 2XL, 3XL, UK 7 ... 42, ONE), at most
   two of them, and strip a DJT or DRJ prefix. A code can yield more than one
   candidate stem+size pair; every candidate is resolved and the row is used only
   if all candidates that resolve name the same single Logic product and size.
3. Looks the pair up in the Logic stock rows. The four godown figures come from the
   Logic split, by row position in stock-rows-all.tsv, so they are Logic's own.
4. Writes the page's row file:
       product <TAB> category <TAB> size <TAB> qty <TAB> price <TAB> stamp <TAB> sku <TAB> PTG <TAB> Jaipur <TAB> Warehouse <TAB> Reserve
   The last four fields are empty when the SKU did not resolve to exactly one Logic
   product and size. Nothing is ever guessed: ambiguous and unmatched rows are blank.
5. Prints the report: rows, pieces, resolved, ambiguous, unmatched, and why.

The page reads the four figures from the row itself; a blank means the row keeps
only its "elsewhere" count.
"""

import argparse
import collections
import csv
import json
import re
import sys

SIZES = ['XXS', 'XS', 'S', 'M', 'L', 'XL', 'XXL', '2XL', '3XL', '4XL', '5XL',
         'UK7', 'UK8', 'UK9', 'UK10', 'UK11', 'ONE',
         '30', '32', '34', '36', '38', '40', '42', '44']
SIZES_BY_LENGTH = sorted(SIZES, key=len, reverse=True)
PREFIXES = ('DJT', 'DRJ')

DEFAULT_MAP = {
    'sku': 'sku',
    'name': 'item_name',
    'size': 'size',
    'qty': 'qty',
    'price': 'price',
    'updated': 'updated',
}


def norm(value):
    return re.sub(r'[^a-z0-9]', '', (value or '').lower())


def normalise_size(size):
    """UK 7 and uk-7 both become UK-7; everything else is upper-cased and trimmed."""
    s = (size or '').strip().upper().replace('_', ' ')
    m = re.match(r'^UK[\s-]*(\d+)$', s)
    if m:
        return 'UK-' + m.group(1)
    return re.sub(r'\s+', '', s)


def strip_tail(code):
    """One trailing size token, if the code ends with one."""
    up = code.upper()
    for size in SIZES_BY_LENGTH:
        if up.endswith(size) and len(code) > len(size):
            return code[:-len(size)], normalise_size(code[-len(size):])
    return None, None


def candidates(code):
    """Every (stem, size) a code can be read as, stripping at most two size tokens."""
    out = []
    current = code.strip()
    taken = []
    for _ in range(2):
        stem, size = strip_tail(current)
        if stem is None:
            break
        taken.insert(0, size)
        current = stem
        out.append((current, ''.join(taken)))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--grid', required=True, help='Unicommerce inventory snapshot CSV')
    ap.add_argument('--logic', default='stock-rows-all.tsv', help='Logic row file the page already uses')
    ap.add_argument('--split', default='stock-data.json', help='Built stock-data.json, for the four godown figures')
    ap.add_argument('--out', default='stock-rows-online.tsv')
    ap.add_argument('--map', default='', help='column overrides, comma separated key=column name')
    args = ap.parse_args()

    colmap = dict(DEFAULT_MAP)
    for pair in filter(None, (p.strip() for p in args.map.split(','))):
        key, _, value = pair.partition('=')
        colmap[key.strip()] = value.strip()

    # Logic side: style token -> products, and product -> size -> split row index.
    logic_rows = [line.rstrip('\n').split('\t') for line in open(args.logic, encoding='utf-8') if line.strip()]
    data = json.load(open(args.split, encoding='utf-8'))
    split_rows = [r.split('\t') for r in data['base']['split']['rows'].split('\n') if r.strip()]
    if len(split_rows) != len(logic_rows):
        sys.exit('the split has %d rows against %d Logic rows: refusing to guess which row is which'
                 % (len(split_rows), len(logic_rows)))

    tokens = collections.defaultdict(set)
    sizes = collections.defaultdict(set)
    index = {}
    for i, row in enumerate(logic_rows):
        product, size = row[0], row[2]
        tokens[norm(product.split(' ')[0])].add(product)
        sizes[product].add(normalise_size(size))
        index[(product, normalise_size(size))] = i

    def resolve(code):
        """Every (product, size) the code can be read as. One distinct pair means a match."""
        found = set()
        for stem, size in candidates(code):
            for key in {norm(stem), re.sub(r'^(djt|drj)', '', norm(stem))}:
                for product in tokens.get(key, ()):
                    if normalise_size(size) in sizes[product]:
                        found.add((product, normalise_size(size)))
        return found

    with open(args.grid, encoding='utf-8-sig') as handle:
        reader = csv.DictReader(handle)
        missing = [c for c in colmap.values() if c not in (reader.fieldnames or [])]
        if missing:
            sys.exit('columns not in the grid: %s. The grid has: %s'
                     % (', '.join(missing), ', '.join(reader.fieldnames or [])))
        grid = list(reader)

    out_rows = []
    stats = collections.Counter()
    pieces = 0
    resolved_pieces = 0
    unmatched, ambiguous = [], []
    for row in grid:
        code = (row[colmap['sku']] or '').strip()
        name = (row[colmap['name']] or '').strip()
        size = (row[colmap['size']] or '').strip()
        try:
            qty = int(float(row[colmap['qty']] or 0))
        except ValueError:
            qty = 0
        try:
            price = float(row[colmap['price']] or 0)
        except ValueError:
            price = 0.0
        updated = (row[colmap['updated']] or '').strip()

        figures = ['', '', '', '']
        hits = resolve(code) if code else set()
        if len(hits) == 1:
            product, logic_size = next(iter(hits))
            figures = split_rows[index[(product, logic_size)]][:4]
            stats['resolved'] += 1
            resolved_pieces += qty
        elif len(hits) > 1:
            stats['ambiguous'] += 1
            ambiguous.append((code, name, sorted(hits)))
        else:
            stats['unmatched'] += 1
            unmatched.append((code, name))

        stats['rows'] += 1
        pieces += qty
        out_rows.append([name, '', size, str(qty), ('%g' % price) if price else '', updated, code] + figures)

    with open(args.out, 'w', encoding='utf-8') as handle:
        for row in out_rows:
            handle.write('\t'.join(row) + '\n')

    print('wrote %s: %d rows, %d pieces' % (args.out, stats['rows'], pieces))
    print('  resolved to one Logic product and size: %d rows (%d pieces)'
          % (stats['resolved'], resolved_pieces))
    print('  ambiguous: %d' % stats['ambiguous'])
    print('  unmatched: %d' % stats['unmatched'])
    if ambiguous:
        print('  ambiguous examples:')
        for code, name, hits in ambiguous[:10]:
            print('    %-26s %-42s %s' % (code, name[:42], hits))
    if unmatched:
        print('  unmatched examples:')
        for code, name in unmatched[:10]:
            print('    %-26s %s' % (code, name[:60]))


if __name__ == '__main__':
    main()
