"""Black Friday simulation: consistent incident impact and evidence, no customer PII."""
import gzip
import json
from pathlib import Path

from fastapi.testclient import TestClient

from portal_logic import aggregate, read_csv, report_text
from web_portal import app, BLACK_FRIDAY, make_ui_data

CLIENT = TestClient(app)
PATH = Path(__file__).with_name('northstar_black_friday_2026.csv.gz')


def test_compressed_synthetic_dataset_has_exact_volume_and_status_codes():
    assert PATH.read_bytes()[:2] == b'\x1f\x8b'
    rows = BLACK_FRIDAY['incidents']
    summary = aggregate(rows)
    assert summary['total'] == 180_000
    assert summary['failed'] == 32_400
    assert summary['rate'] == 18.0
    assert summary['status_counts'][200] == 147_600
    assert summary['status_counts'][429] == 28_000
    assert summary['status_counts'][503] == 4_400


def test_affected_sessions_are_deduplicated_not_api_attempts():
    summary = aggregate(BLACK_FRIDAY['incidents'])
    assert summary['affected_sessions'] == 10_240
    assert summary['observed_recoveries'] == 6_880
    assert summary['no_later_success'] == 3_360
    assert summary['session_coverage'] == 180_000
    assert summary['affected_sessions'] < summary['failed']
    assert len(summary['retries']) == 12


def test_two_black_friday_spike_windows_and_calibrated_threshold():
    summary = aggregate(BLACK_FRIDAY['incidents'])
    assert summary['spike_threshold'] > 4
    data = make_ui_data(BLACK_FRIDAY['incidents'], BLACK_FRIDAY, '24h', None)
    assert [x['window'] for x in data['SPIKES']] == ['09:11 to 09:26','09:38 to 09:54']
    assert sum(x['ids_count'] for x in data['SPIKES']) <= 28_000
    assert sum(bool(x) for heat in data['HEAT_ROWS'] for x in heat['values']) > 20


def test_default_page_identifies_fictional_case_and_switches_to_general_demo():
    html = CLIENT.get('/').text
    assert 'NorthStar Electronics' in html
    assert 'FICTIONAL ENTERPRISE ESCALATION' in html
    assert 'Black Friday: 10,240 shopper sessions affected' in html
    assert '32,400 failures' in html
    assert 'No later success observed' in html
    assert 'href="/?case=showcase"' in html
    smaller = CLIENT.get('/?case=showcase').text
    assert '112 accepted records' in smaller
    assert '10,240 shopper sessions affected' not in smaller


def test_downloads_report_customer_impact_with_caveats():
    r = CLIENT.get('/report?kind=json')
    assert r.status_code == 200
    d = r.json()
    assert d['scenario'] == 'blackfriday'
    assert d['affected_shopper_sessions'] == 10_240
    assert d['observed_later_success_sessions'] == 6_880
    assert d['sessions_with_no_later_success_observed'] == 3_360
    assert d['status_counts']['429'] == 28_000
    assert d['status_counts']['503'] == 4_400
    assert any('synthetic' in x.lower() for x in d['limitations'])
    md = CLIENT.get('/report?kind=md').text
    assert 'FICTIONAL SIMULATION' in md
    assert 'Distinct sessions with failed calls: 10,240' in md
    assert 'Sessions with a later successful response: 6,880' in md
    assert 'These are synthetic sessions' in md
    assert len(md) < 30_000  # Compact handoff; 32k request IDs are not dumped into a memo.


def test_gzip_csv_upload_uses_real_data_not_a_hardcoded_card():
    result = CLIENT.post('/upload', files={'file': ('northstar_black_friday_2026.csv.gz', PATH.read_bytes(), 'application/gzip')}, follow_redirects=True)
    assert result.status_code == 200
    assert '180,000 accepted records' in result.text
    sid = result.url.params['sid']
    evidence = CLIENT.get('/report', params={'sid':sid,'kind':'json'}).json()
    assert evidence['accepted_requests'] == 180_000
    assert evidence['affected_shopper_sessions'] == 10_240


def test_corrupted_compressed_csv_fails_gracefully():
    try:
        read_csv(b'\x1f\x8bnot-really-gzip')
    except ValueError as err:
        assert 'compressed CSV' in str(err)
    else:
        raise AssertionError('Expected a user-readable invalid-gzip exception')


def test_search_reaches_last_record_in_large_dataset_and_counts_429s():
    result = CLIENT.get('/search', params={'q':'bf_0180000'}).json()
    assert result['total'] == 1
    assert result['matches'][0]['id'] == 'bf_0180000'
    status = CLIENT.get('/search',params={'q':'429'}).json()
    assert status['total'] == 28_000
    assert len(status['matches']) == 12
