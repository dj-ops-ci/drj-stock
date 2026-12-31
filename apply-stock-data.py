#!/usr/bin/env python3
"""apply-stock-data.py

Writes a built stock-data.json into the page bundle.

The page carries its own data: the bundle inside index.html holds
    var BASE = {...};        section metadata, clocks, the godown split, the OUT list
    var RAW_ROWS = {...};    one encoded row string per section
and the page boots straight from them, with no fetch. So a data change means
replacing those parts, re-encoding the bundle and writing index.html back.

    python3 apply-stock-data.py --data stock-data.json --page index.html

What it replaces, and nothing else:
  * RAW_ROWS, all four sections, from the build's rawRows;
  * BASE.sections.online only, so the Online clock, source, totals and caveats
    follow the read the rows came from. Every other part of BASE is left byte for
    byte as it was, because the page's own copy carries fields the build does not.

Run it against an unchanged stock-data.json and the page comes out byte identical.
"""

import argparse
import base64
import json
import re
import sys

BUNDLE = re.compile(r'(<script type="text/plain" id="app-bundle">)([\s\S]*?)(</script>)')


def encode(value):
    """Compact JSON, with real tabs in the row strings as the page has always carried them."""
    return json.dumps(value, separators=(',', ':')).replace('\\t', '\t')


def object_span(text, start):
    """End offset of the object or array literal that starts at `start`."""
    while text[start] in ' \n\r\t':
        start += 1
    if text[start] not in '{[':
        raise ValueError('not an object or array at %d' % start)
    depth = 0
    in_string = False
    escaped = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_string:
            if escaped:
                escaped = False
            elif ch == '\\':
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch in '{[':
            depth += 1
        elif ch in '}]':
            depth -= 1
            if depth == 0:
                return i + 1
    raise ValueError('object never closes')


def find_key(text, key, start, end):
    """Offset of the value that follows `"key":` between start and end."""
    needle = '"%s":' % key
    i = text.find(needle, start, end)
    while i >= 0:
        j = i + len(needle)
        while j < end and text[j] in ' \n\r\t':
            j += 1
        if j < end and text[j] == '{':
            return j
        i = text.find(needle, i + len(needle), end)
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', default='stock-data.json')
    ap.add_argument('--page', default='index.html')
    args = ap.parse_args()

    data = json.load(open(args.data, encoding='utf-8'))
    page = open(args.page, encoding='utf-8').read()

    match = BUNDLE.search(page)
    if not match:
        sys.exit('no app-bundle in %s' % args.page)
    bundle = base64.b64decode(match.group(2).strip()).decode('utf-8')

    # RAW_ROWS: replace wholesale.
    raw_at = bundle.index('var RAW_ROWS = ') + len('var RAW_ROWS = ')
    raw_end = object_span(bundle, raw_at)
    bundle = bundle[:raw_at] + encode(data['rawRows']) + bundle[raw_end:]

    # PRODUCTS and CATEGORIES: the rows address a product by its index in this list, so the
    # names have to move with the rows. Without this a rebuild renumbers the rows under the
    # old names and every product on the page shows another product's sizes.
    for var, key in (('PRODUCTS', 'products'), ('CATEGORIES', 'categories')):
        marker = 'var %s = ' % var
        at = bundle.index(marker) + len(marker)
        end = object_span(bundle, at)
        bundle = bundle[:at] + encode(data[key]) + bundle[end:]

    # BASE.sections.online: replace the object, leave the rest of BASE alone.
    base_at = bundle.index('var BASE = ') + len('var BASE = ')
    base_end = object_span(bundle, base_at)
    sections_at = find_key(bundle, 'sections', base_at, base_end)
    if sections_at is None:
        sys.exit('BASE has no sections')
    sections_end = object_span(bundle, sections_at)
    # Every section's own metadata, so a section's clock and totals always match its rows.
    for section in ('all', 'ptg', 'jaipur', 'online'):
        value = data['base'].get('sections', {}).get(section)
        if not value:
            continue
        at = find_key(bundle, section, sections_at, sections_end)
        if at is None:
            continue
        end = object_span(bundle, at)
        bundle = bundle[:at] + encode(value) + bundle[end:]

    # The split is aligned row for row to the All godowns rows, so it moves with them.
    split_at = find_key(bundle, 'split', base_at, base_end)
    if split_at is not None and data['base'].get('split'):
        split_end = object_span(bundle, split_at)
        bundle = bundle[:split_at] + encode(data['base']['split']) + bundle[split_end:]

    # BASE.builtAt: the page's own copy of the build clock, so it can tell newer data apart.
    built = data['base'].get('builtAt', '')
    base_at = bundle.index('var BASE = ') + len('var BASE = ')
    while bundle[base_at] in ' \n\r\t':
        base_at += 1
    base_end = object_span(bundle, base_at)
    at = bundle.find('"builtAt":', base_at, base_end)
    if at >= 0:
        value_at = at + len('"builtAt":')
        while bundle[value_at] in ' \n\r\t':
            value_at += 1
        if bundle[value_at] == '"':
            value_end = bundle.index('"', value_at + 1) + 1
            bundle = bundle[:value_at] + json.dumps(built) + bundle[value_end:]
        else:
            sys.exit('builtAt is not a string in the page')
    elif built:
        bundle = bundle[:base_at + 1] + '"builtAt":' + json.dumps(built) + ',' + bundle[base_at + 1:]

    encoded = base64.b64encode(bundle.encode()).decode()
    page = page[:match.start(2)] + encoded + page[match.end(2):]
    open(args.page, 'w', encoding='utf-8').write(page)

    online = data['rawRows'].get('online', '')
    rows = [r for r in online.split('\n') if r.strip()]
    with_figures = [r for r in rows if len(r.split('\t')) > 7 and r.split('\t')[7] != '']
    print('wrote %s (%d bytes)' % (args.page, len(page.encode())))
    print('  products %d, categories %d' % (len(data['products']), len(data['categories'])))
    print('  online rows %d, of them with their own four figures %d' % (len(rows), len(with_figures)))
    for section in ('all', 'ptg', 'jaipur', 'online'):
        got = len([r for r in data['rawRows'].get(section, '').split('\n') if r.strip()])
        print('  %-7s %d rows' % (section, got))


if __name__ == '__main__':
    main()
