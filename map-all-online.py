#!/usr/bin/env python3
"""map-all-online.py

Puts each Logic row's online pieces into the All godowns row file, as a fifth
figure that sits beside the four Logic godowns and is never added to them.

    python3 map-all-online.py --logic stock-rows-all.tsv --online stock-rows-online.tsv \
        --out stock-rows-all.tsv

How a listing is tied to a Logic product: the listing name is normalised (drop a
leading "The", drop a trailing size, remove spaces and punctuation, lower case), and
every Logic style token of five characters or more that appears inside it is
collected. Exactly one Logic product found means a match. Two or more, or none,
means the listing is left out, because the page must not pick the nearest.

What is written: column 12 of each Logic row is that row's online pieces, or empty
when the product has no matched listing or the listing does not carry that size.
Sizes match after normalising, including a bare 7 against UK-7. Nothing else in the
row file changes, so the split stays aligned row for row.
"""

import argparse
import collections
import re
import sys

SIZES = ['XXS', 'XS', 'S', 'M', 'L', 'XL', 'XXL', '2XL', '3XL', '4XL', '5XL',
         'UK7', 'UK8', 'UK9', 'UK10', 'UK11', 'ONE',
         '30', '32', '34', '36', '38', '40', '42', '44']


def norm(value):
    return re.sub(r'[^a-z0-9]', '', (value or '').lower())


def strip_size_tail(text):
    s = text.strip()
    pattern = '|'.join(sorted(SIZES, key=len, reverse=True))
    m = re.match(r'^(.*?)[\s\-_]+(' + pattern + r')$', s, re.I)
    if m:
        return m.group(1)
    for size in sorted(SIZES, key=len, reverse=True):
        if s.upper().endswith(size) and len(s) > len(size):
            return s[:-len(size)]
    return s


def name_key(name):
    return norm(strip_size_tail(re.sub(r'^the\s+', '', (name or '').strip(), flags=re.I)))


def size_key(size):
    s = (size or '').strip().upper().replace('_', ' ')
    m = re.match(r'^UK[\s-]*(\d+)$', s)
    if m:
        return 'UK-' + m.group(1)
    if re.match(r'^\d+$', s) and 5 <= int(s) <= 13:
        return 'UK-' + s
    return re.sub(r'\s+', '', s)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--logic', default='stock-rows-all.tsv')
    ap.add_argument('--online', default='stock-rows-online.tsv')
    ap.add_argument('--out', default='stock-rows-all.tsv')
    args = ap.parse_args()

    logic = [line.rstrip('\n').split('\t') for line in open(args.logic, encoding='utf-8') if line.strip()]
    online = [line.rstrip('\n').split('\t') for line in open(args.online, encoding='utf-8') if line.strip()]

    tokens = collections.defaultdict(set)
    for row in logic:
        tokens[norm(row[0].split(' ')[0])].add(row[0])
    candidates = [t for t in tokens if len(t) >= 5]

    listings = {}
    ambiguous, none = set(), set()
    for name in {row[0] for row in online}:
        key = name_key(name)
        hits = set()
        for token in candidates:
            if token in key:
                hits |= tokens[token]
        if len(hits) == 1:
            listings[name] = next(iter(hits))
        elif len(hits) > 1:
            ambiguous.add(name)
        else:
            none.add(name)

    # pieces per (product, size) from the matched listings only
    pieces = collections.defaultdict(int)
    for row in online:
        product = listings.get(row[0])
        if not product:
            continue
        try:
            qty = int(float(row[3] or 0))
        except ValueError:
            qty = 0
        pieces[(product, size_key(row[2]))] += qty

    written = 0
    out = []
    for row in logic:
        while len(row) < 12:
            row.append('')
        product, size = row[0], size_key(row[2])
        if product in set(listings.values()):
            # A matched listing is that product's online presence: a size it does not
            # carry has nothing online, which is a real zero, not an unknown.
            row[11] = str(pieces.get((product, size), 0))
            written += 1
        else:
            row[11] = ''
        out.append(row)

    with open(args.out, 'w', encoding='utf-8') as handle:
        for row in out:
            handle.write('\t'.join(row) + '\n')

    covered = sum(pieces.values())
    total = sum(int(float(r[3] or 0)) for r in online)
    print('wrote %s: %d rows, %d with an online figure' % (args.out, len(out), written))
    print('  listings matched: %d of %d, ambiguous %d, no match %d'
          % (len(listings), len({r[0] for r in online}), len(ambiguous), len(none)))
    print('  products with an online figure: %d' % len({p for p, _ in pieces}))
    print('  online pieces carried: %d of %d (%.1f%%)'
          % (covered, total, 100.0 * covered / total if total else 0))


if __name__ == '__main__':
    main()
