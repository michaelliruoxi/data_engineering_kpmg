"""Read-only check of TWO explicitly downloaded samples, not all 40 filings."""
import argparse
from pathlib import Path
from lxml import html
from sec_pipeline.report_cleaning import (
    clean_report, _render, _normalize_fragments, _AUDITED_BLOCK_TAGS,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-dir', type=Path, default=Path.home() / 'Downloads')
    args = parser.parse_args()
    for ticker, form, filename in [('CAH', '10-K', 'cah-20260630.html'),
                                   ('INTC', '10-Q', 'intc-20260627.html')]:
        path = args.source_dir / filename
        if not path.is_file():
            raise SystemExit(f'Missing original HTML: {path}')
        source = path.read_bytes()
        doc = html.document_fromstring(source, parser=html.HTMLParser(encoding='utf-8', no_network=True))
        unchanged_v4_text, _ = _normalize_fragments(_render(
            doc, track_links=True, note_marks=True, block_tags=_AUDITED_BLOCK_TAGS))
        result = clean_report(path, form=form, report_version='report-v5-source-headings')
        assert result.full_text == unchanged_v4_text, 'Rendered text changed'
        assert len(result.sections) > 2, 'Section recovery failed'
        assert result.sections[0]['offset_start'] == 0
        assert result.sections[-1]['offset_end'] == len(result.full_text)
        assert len({s['section_id'] for s in result.sections}) == len(result.sections)
        assert ''.join(result.full_text[s['offset_start']:s['offset_end']] for s in result.sections) == result.full_text
        for i, section in enumerate(result.sections):
            assert section['offset_start'] < section['offset_end']
            if i:
                assert result.sections[i-1]['offset_end'] == section['offset_start']
            locator = section['source_locator']
            assert len(doc.xpath(locator['xpath'])) == 1, 'Source XPath did not resolve uniquely'
            if 'toc_xpath' in locator:
                assert len(doc.xpath(locator['toc_xpath'])) == 1
            if 'target_xpath' in locator:
                assert len(doc.xpath(locator['target_xpath'])) == 1
        kinds = {s['section_type'] for s in result.sections}
        expected = {'mda', 'risk_factors', 'financial_statements'}
        if ticker == 'CAH':
            expected |= {'business', 'cybersecurity'}
        else:
            expected |= {'controls'}
        assert expected <= kinds, f'Missing expected source topics: {expected-kinds}'
        print(f'{ticker}: {len(result.sections)} sections; text/partition/unique IDs/XPaths/topic checks PASS')
        for section in result.sections:
            print(f"  {section['section_type']}: {section['title']}")
    print('Scope: two sample files only. No database writes. Full-history QA and deployment remain pending.')


if __name__ == '__main__':
    main()
