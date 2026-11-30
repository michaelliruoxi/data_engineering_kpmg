"""Offline regression tests for opt-in source-heading recovery."""
import tempfile
import unittest
from pathlib import Path

from lxml import html
from sec_pipeline.report_cleaning import (
    _render, _normalize_fragments, _AUDITED_BLOCK_TAGS, clean_report,
)
from sec_pipeline.toc_sections import source_heading_sections


TITLES = ['Business', 'Risk Factors', 'Cybersecurity', 'Properties',
          'Legal Proceedings', 'Controls and Procedures']


def fixture(*, numeric=False, prefix='', hidden=False, duplicate=False):
    rows = ''.join(f'<tr><td>{i+1 if numeric else ""}{title}</td>'
                   f'<td><a href="#s{i}">{i+1}</a></td></tr>'
                   for i, title in enumerate(TITLES))
    body = ''.join(f'<div id="s{i}" {"hidden" if hidden else ""}></div>'
                   f'<h2 {"hidden" if hidden else ""}>{title}</h2><p>Body {i} with 1,234.56.</p>'
                   for i, title in enumerate(TITLES))
    return f'<html><body>{prefix}<table>{rows}</table>{body}' + (
        '<div id="s0"></div>' if duplicate else '') + '</body></html>'


def recover(source):
    doc = html.document_fromstring(source)
    text, annotations = _normalize_fragments(_render(
        doc, track_links=True, note_marks=True, block_tags=_AUDITED_BLOCK_TAGS))
    anchors = [value[0] if value is not None else None for value in annotations]
    return doc, text, source_heading_sections(doc, text, anchors)


class TocSectionsTest(unittest.TestCase):
    def test_page_only_links_recover_body_not_contents(self):
        doc, text, sections = recover(fixture())
        self.assertEqual(len(sections), 7)
        self.assertEqual([s['title'] for s in sections[1:]], TITLES)
        self.assertEqual(sections[0]['section_type'], 'unknown')
        for section in sections[1:]:
            self.assertEqual(len(doc.xpath(section['source_locator']['xpath'])), 1)
            self.assertIsNone(section['item'])
            self.assertIsNone(section['part'])
            self.assertTrue(text[section['offset_start']:].startswith(section['title']))

    def test_complete_nonoverlapping_partition(self):
        _, text, sections = recover(fixture(prefix='<p>封面 😀</p>'))
        self.assertEqual(sections[0]['offset_start'], 0)
        self.assertEqual(sections[-1]['offset_end'], len(text))
        self.assertEqual(''.join(text[s['offset_start']:s['offset_end']] for s in sections), text)
        self.assertTrue(all(a['offset_end'] == b['offset_start'] for a, b in zip(sections, sections[1:])))

    def test_numbered_cross_reference_is_not_toc(self):
        self.assertEqual(recover(fixture(numeric=True))[2], [])

    def test_hidden_target_not_used(self):
        self.assertEqual(recover(fixture(hidden=True))[2], [])

    def test_duplicate_target_not_used(self):
        self.assertEqual(recover(fixture(duplicate=True))[2], [])

    def test_unsupported_titles_stay_unknown(self):
        source = fixture().replace('Business', 'Unfamiliar Original Heading')
        sections = recover(source)[2]
        self.assertEqual(sections[1]['section_type'], 'unknown')

    def test_opt_in_and_text_unchanged(self):
        # Numbered headings need no dependency on table extraction.
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'sample.html'
            path.write_text('<h1>Item 1. Business</h1><p>Original text.</p>', encoding='utf-8')
            reports = [clean_report(path, form='10-K', report_version=version)
                       for version in ['report-v1', 'report-v4', 'report-v5-source-headings']]
        self.assertEqual(reports[0], reports[1])
        self.assertEqual(reports[1], reports[2])


if __name__ == '__main__':
    unittest.main()
