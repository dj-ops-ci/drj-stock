#!/usr/bin/env python3
"""rebuild-all.py - refresh the All godowns section from a Logic round's closing stock.

    python3 rebuild-all.py --stock a761_stock.csv --clock 2026-12-30T23:38:07.062+05:30 [--write]

What it refreshes, and what it deliberately leaves alone:
  * All godowns rows, from the round's item-wise closing stock grid.
  * All godowns clock, totals and source line, from that same read.
  * The four-way split is carried forward by product and size, not by row position,
    because the row set changes as items sell out. A row that did not exist at the
    godown read gets no split, and the page then shows no four figures for it rather
    than four zeros. The split's own clocks are untouched.
  * PTG, Jaipur and Online are not touched at all.
  * The online figure on an All godowns row is carried forward by product and size.

Without --write it prints what it would change and writes nothing.
"""

import argparse
import csv
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def rows_of(path):
    return [line.rstrip('\n').split('\t') for line in open(path, encoding='utf-8') if line.strip()]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--stock', required=True, help="the round's item-wise closing stock CSV")
    ap.add_argument('--clock', required=True, help="that read's own capture clock, ISO with offset")
    ap.add_argument('--dir', default=HERE)
    ap.add_argument('--write', action='store_true')
    args = ap.parse_args()

    all_path = os.path.join(args.dir, 'stock-rows-all.tsv')
    meta_path = os.path.join(args.dir, 'stock-meta.json')
    old_rows = rows_of(all_path)
    meta = json.load(open(meta_path, encoding='utf-8'))

    # The split is aligned to the old row order; index it by product and size so it can
    # be carried to the new rows whatever order they come in.
    split_rows = [r.split('\t') for r in meta['split']['rows'].split('\n') if r.strip()]
    if len(split_rows) != len(old_rows):
        sys.exit('the split has %d rows against %d rows in %s: refusing to guess'
                 % (len(split_rows), len(old_rows), all_path))
    carry = {}
    online_carry = {}
    for row, split in zip(old_rows, split_rows):
        key = (row[0], row[2])
        carry[key] = split[:4]
        if len(row) > 11 and row[11] != '':
            online_carry[key] = row[11]

    # The new rows, from the round's own grid.
    with open(args.stock, encoding='utf-8-sig') as handle:
        grid = list(csv.DictReader(handle))
    new_rows = []
    units = 0
    value_sale = 0.0
    value_mrp = 0.0
    for r in grid:
        name = (r.get('ITEM NAME') or '').strip()
        if not name:
            continue
        try:
            qty = int(float(r.get('CLOSING STOCK') or 0))
        except ValueError:
            qty = 0
        try:
            price = float((r.get('SALE RATE') or '0').replace(',', ''))
        except ValueError:
            price = 0.0
        try:
            value_sale += float((r.get('CLOSING VALUE(SALE RATE)') or '0').replace(',', ''))
            value_mrp += float((r.get('CLOSING VALUE(MRP)') or '0').replace(',', ''))
        except ValueError:
            pass
        units += qty
        new_rows.append([
            name,
            (r.get('CATEGORY') or '').strip(),
            (r.get('PACK/SIZE') or '').strip(),
            str(qty),
            ('%g' % price) if price else '',
            '',
            '',
            '', '', '', '',
            online_carry.get((name, (r.get('PACK/SIZE') or '').strip()), ''),
        ])

    # Split rows for the new row set, blank where the godown read had nothing for it.
    new_split = []
    carried = 0
    for row in new_rows:
        four = carry.get((row[0], row[2]))
        if four:
            carried += 1
            new_split.append('\t'.join(four))
        else:
            new_split.append('\t\t\t')

    print('rows %d -> %d, units %d -> %d' % (len(old_rows), len(new_rows), sum(int(r[3]) for r in old_rows), units))
    print('split carried to %d rows, %d rows have no godown figure' % (carried, len(new_rows) - carried))
    print('online figure carried to %d rows' % sum(1 for r in new_rows if r[11] != ''))
    print('all clock %s -> %s' % (meta['sections']['all'].get('clock'), args.clock))
    print('totals: rows %d, units %d, valueSale %d, valueMrp %d'
          % (len(new_rows), units, round(value_sale), round(value_mrp)))
    if not args.write:
        print('nothing written (pass --write)')
        return 0

    with open(all_path, 'w', encoding='utf-8') as handle:
        for row in new_rows:
            handle.write('\t'.join(row) + '\n')

    meta['sections']['all']['clock'] = args.clock
    meta['sections']['all']['totals'] = {
        'units': units,
        'rows': len(new_rows),
        'valueSale': round(value_sale),
        'valueMrp': round(value_mrp),
    }
    meta['sections']['all']['asOf'] = args.clock[:10]
    meta['split']['rows'] = '\n'.join(new_split)
    json.dump(meta, open(meta_path, 'w', encoding='utf-8'), ensure_ascii=False)
    print('wrote %s and %s' % (all_path, meta_path))

    for step in (['node', 'build-stock-data.mjs', '--dir', args.dir],
                 ['python3', 'apply-stock-data.py', '--data', os.path.join(args.dir, 'stock-data.json'),
                  '--page', os.path.join(args.dir, 'index.html')]):
        out = subprocess.run(step, cwd=args.dir, capture_output=True, text=True)
        print(out.stdout.strip() or out.stderr.strip())
        if out.returncode != 0:
            sys.exit('%s failed' % step[1])
    return 0


if __name__ == '__main__':
    sys.exit(main())
