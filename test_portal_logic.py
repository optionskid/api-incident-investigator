import csv
import io
from pathlib import Path
import pytest
from portal_logic import read_csv, aggregate, report_text, chart_data, scrub


def test_sample_csv_pipeline():
    raw = Path(__file__).with_name('demo_api_logs.csv').read_bytes()
    parsed = read_csv(raw)
    stats = aggregate(parsed['incidents'])
    assert stats['total'] == 94
    assert stats['failed'] > 0
    assert stats['p95_latency_ms'] is not None
    assert stats['spikes']
    assert stats['retries']['op_batch_42']['retry_count'] == 3
    assert 'FAKE_TEST_TOKEN_123' not in str(parsed['incidents'])
    assert parsed['redacted_fields'] >= 1
    assert chart_data(parsed['incidents'])['heatmap'] is not None
    assert 'op_batch_42' in report_text(parsed['incidents'], parsed['invalid_rows'], parsed['redacted_fields'])


def test_bad_csv_skips_one_record():
    parsed = read_csv(Path(__file__).with_name('bad_test_upload.csv').read_bytes())
    assert len(parsed['incidents']) == 2
    assert parsed['invalid_rows'] == [3]
    assert aggregate(parsed['incidents'])['failed'] == 1


def test_missing_required_columns_rejected():
    with pytest.raises(ValueError, match='Missing required CSV columns'):
        read_csv('timestamp,status\n2026-11-20T09:00:00,200\n')


def test_bad_timestamp_skipped():
    parsed = read_csv('timestamp,request_id,status,error_code\nnot-time,a,429,rate_limit_exceeded\n')
    assert parsed['incidents'] == []
    assert parsed['invalid_rows'] == [2]


def test_redaction_and_sensitive_columns():
    s, changed = scrub('Authorization: Bearer FAKE_TEST_TOKEN_123')
    assert changed and s == 'Authorization: Bearer [REDACTED]'
    s, changed = scrub('my-secret', 'api_key')
    assert changed and s == '[REDACTED]'
    s, changed = scrub('x-api-key: FAKE123456789')
    assert changed and s == 'x-api-key: [REDACTED]'


def test_no_false_retry_alert_from_unrelated_429():
    src = 'timestamp,request_id,status,error_code\n' + ''.join(
        f'2026-11-20T09:00:0{i},r{i},429,rate_limit_exceeded\n' for i in range(4))
    stats = aggregate(read_csv(src)['incidents'])
    assert stats['spikes']
    assert not stats['retries']
    assert not stats['retry_metadata_complete']


def test_reports_state_limitations():
    p = read_csv('timestamp,request_id,status,error_code\n2026-11-20T10:00:00,x,429,rate_limit_exceeded\n')
    report = report_text(p['incidents'], p['invalid_rows'], p['redacted_fields'])
    assert 'LIMITATION:' in report
    assert 'not a root-cause determination' in report


def test_http_201_is_successful():
    from investigation_core import investigate
    assert investigate(201, '') == 'Request successful'
