"""Read-only check of TWO explicitly downloaded samples, not all 40 filings."""
import argparse
from pathlib import Path
from lxml import html
from sec_pipeline.report_cleaning import (
    clean_report, _render, _normalize_fragments, _AUDITED_BLOCK_TAGS,
)

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = [('CAH', '10-K', '0000721371-26-000038', 'cah-20260630'),
           ('INTC', '10-Q', '0000050863-26-000157', 'intc-20260627')]


def find_source(source_dir, accession, stem):
    """The sample as saved by hand (.html) or as the archive holds it (.htm, under its accession)."""
    folders = (source_dir, source_dir / accession, ROOT / 'data' / 'raw' / 'sec' / accession)
    candidates = [folder / (stem + suffix) for folder in folders for suffix in ('.html', '.htm')]
    for path in candidates:
        if path.is_file():
            return path
    raise SystemExit('Missing original HTML; looked for:\n  ' + '\n  '.join(str(path) for path in candidates))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-dir', type=Path, default=Path.home() / 'Downloads',
                        help='Folder with the two documents; the local archive under data/raw/sec is the fallback.')
    args = parser.parse_args()
    for ticker, form, accession, stem in SAMPLES:
        path = find_source(args.source_dir, accession, stem)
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
        print(f'{ticker}: {path}')
        print(f'{ticker}: {len(result.sections)} sections; text/partition/unique IDs/XPaths/topic checks PASS')
        for section in result.sections:
            print(f"  {section['section_type']}: {section['title']}")
    print('Scope: two sample files only. No database writes. Full-history QA and deployment remain pending.')


if __name__ == '__main__':
    main()
