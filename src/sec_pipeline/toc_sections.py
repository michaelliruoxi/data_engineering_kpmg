"""Source-backed unnumbered headings, opt-in; never infer SEC Item numbers.

Resolve contents-table links against the unchanged DOM. A cross-reference
index is not a contents table and may reference overlapping document ranges.
"""
import re
from urllib.parse import unquote

from .source_locators import source_xpath


def _text(value):
    return " ".join(value.replace("|", " ").split()).strip()


def _key(value):
    return re.sub(r"[^a-z0-9]", "", value.lower())


def _kind(title):
    value = title.upper().replace("’", "'")
    if re.match(r"MANAGEMENT'?S DISCUSSION", value):
        return "mda"
    for pattern, kind in [
        (r"BUSINESS$", "business"), (r"RISK FACTORS$", "risk_factors"),
        (r"CYBERSECURITY$", "cybersecurity"), (r"PROPERTIES$", "properties"),
        (r"LEGAL PROCEEDINGS$", "legal_proceedings"),
        (r"QUANTITATIVE AND QUALITATIVE DISCLOSURES", "market_risk"),
        (r"CONTROLS (?:AND|&) PROCEDURES$", "controls"),
        (r"(?:CONSOLIDATED |CONDENSED |COMBINED )*(?:FINANCIAL STATEMENTS|BALANCE SHEETS|STATEMENTS OF)", "financial_statements"),
        (r"NOTES TO .*FINANCIAL STATEMENTS", "financial_statements"),
        (r"MARKET FOR .*COMMON EQUITY", "market_equity"),
        (r"DIRECTORS,? EXECUTIVE OFFICERS", "directors_governance"),
        (r"(?:INDEX TO )?EXHIBITS$", "exhibits"),
        (r"SIGNATURES?$", "signatures"),
        (r"ISSUER PURCHASES OF EQUITY SECURITIES$", "equity_sales"),
    ]:
        if re.match(pattern, value):
            return kind
    return "unknown"


def source_heading_sections(document, full_text, anchors):
    """Partition source-backed body headings in physical document order.

    Unknown TOC headings are retained as unknown, never inherited from a prior
    topic. Numbered cross-reference rows, page ranges, ambiguous targets and
    hidden/unrendered targets do not establish boundaries. No DOM is mutated.
    """
    order = {node: index for index, node in enumerate(document.iter())}
    tree = document.getroottree()
    lines, offset = [], 0
    for line in full_text.splitlines(keepends=True):
        anchor = anchors[offset]
        if anchor is not None and line.strip():
            lines.append((offset, _text(line), anchor))
        offset += len(line)
    candidates = []
    for table in document.xpath('//table'):
        rows = table.xpath('./tr|./thead/tr|./tbody/tr|./tfoot/tr')
        entries, groups = [], []
        group_kind = None
        for row in rows:
            cells = [_text(' '.join(cell.itertext())) for cell in row.xpath('./td|./th')]
            cells = [cell for cell in cells if cell]
            title = ' '.join(cells)
            if re.match(r'^(?:ITEM\b|PART\b|\d)', title, re.I):
                continue
            links = row.xpath('.//a[starts-with(@href,"#")]')
            if not links and title and title.upper() != 'PAGE':
                group_kind = _kind(title)
                if group_kind == 'mda':
                    groups.append((re.sub(r'\s*\(MD&A\)\s*$', '', title, flags=re.I), row))
            targets = {unquote(link.get('href')[1:]) for link in links if link.get('href')[1:]}
            if len(targets) != 1:
                continue
            title = re.sub(r'\s+\d+(?:\s*[-–]\s*\d+)?$', '', title).strip()
            if not title or title.upper() in {'TABLE OF CONTENTS', 'PAGE'}:
                continue
            found = document.xpath('//*[@id=$value or @name=$value]', value=next(iter(targets)))
            if len(found) != 1:
                continue
            target = found[0]
            if target in table.iter() or order[target] <= order[table]:
                continue
            entries.append((title, row, target, next(iter(targets)), group_kind))
        # A prose cross-reference or a single linked financial table is not TOC.
        if len(entries) < 6:
            continue
        for title, row, target, target_id, parent_kind in entries:
            matches = []
            for start, body_title, anchor in lines:
                distance = order[anchor] - order[target]
                # A fragment can be an empty child inside the rendered heading.
                # Its outer block precedes it in preorder but is still its owner.
                owns_target = target in anchor.iterdescendants()
                if (not (0 <= distance <= 60 or owns_target)
                        or anchor in table.iter()):
                    continue
                if _key(body_title) != _key(title):
                    continue
                matches.append((start, body_title, anchor))
            if not matches:
                continue
            start, body_title, anchor = min(matches, key=lambda value: value[0])
            candidates.append({
                # One page-level fragment may introduce several TOC headings.
                # Bind identity to the matched character position as well.
                'section_id': f'source-heading-{target_id}-at-{start}',
                'title': body_title, 'original_title': body_title,
                'section_type': ('mda' if _kind(body_title) == 'unknown' and parent_kind == 'mda'
                                 else _kind(body_title)), 'part': None, 'item': None,
                'offset_start': start, 'validation_status': 'unverified' if _kind(body_title) == 'unknown' and parent_kind != 'mda' else 'detected',
                'source_locator': {
                    'heading_method': 'original_toc_target_title_match',
                    'toc_xpath': source_xpath(tree, row),
                    'target_xpath': source_xpath(tree, target),
                    'target_element_id': target_id,
                    'xpath': source_xpath(tree, anchor),
                },
            })
        # An unlinked MD&A group label can have an exact, prominent body
        # heading before its linked subsections. Do not confuse glossary rows
        # or body prose with that heading; require one visible large-type match.
        for title, row in groups:
            matches = []
            for start, body_title, anchor in lines:
                if order[anchor] <= order[table] or _key(body_title) != _key(title):
                    continue
                if any(node.get('href') for node in anchor.iter()):
                    continue
                prominent = any(
                    re.search(r'font-size\s*:\s*(?:1[4-9]|[2-9]\d)(?:\.\d+)?pt', node.get('style', ''), re.I)
                    for node in anchor.iter())
                if prominent:
                    matches.append((start, body_title, anchor))
            if len(matches) != 1:
                continue
            start, body_title, anchor = matches[0]
            candidates.append({
                'section_id': 'source-heading-mda-group-' + str(order[anchor]),
                'title': body_title, 'original_title': body_title,
                'section_type': 'mda', 'part': None, 'item': None,
                'offset_start': start, 'validation_status': 'detected',
                'source_locator': {'heading_method': 'toc_group_unique_prominent_title',
                                   'toc_xpath': source_xpath(tree, row),
                                   'xpath': source_xpath(tree, anchor)},
            })
    by_start = {}
    for candidate in candidates:
        previous = by_start.get(candidate['offset_start'])
        if previous is None:
            by_start[candidate['offset_start']] = candidate
        elif previous['title'] != candidate['title']:
            return []  # conflicting source evidence: do not guess
    result = sorted(by_start.values(), key=lambda value: value['offset_start'])
    if len({section['section_id'] for section in result}) != len(result):
        return []  # never return keys that downstream normalization rejects
    if len(result) < 6:
        return []
    if result[0]['offset_start']:
        result.insert(0, {'section_id': 'unclassified-prefix', 'section_type': 'unknown',
                         'title': 'Unclassified Content', 'original_title': 'Unclassified Content',
                         'part': None, 'item': None, 'offset_start': 0,
                         'validation_status': 'unverified', 'source_locator': {}})
    for index, section in enumerate(result):
        section['offset_end'] = result[index + 1]['offset_start'] if index + 1 < len(result) else len(full_text)
    return result
