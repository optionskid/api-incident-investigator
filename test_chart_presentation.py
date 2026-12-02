"""Regression checks for the misleading short-trace chart presentation."""
from pathlib import Path

from portal_logic import read_csv
from web_portal import make_ui_data, render_page, traffic_buckets

ROOT = Path(__file__).resolve().parent


def _retry_data():
    state = read_csv((ROOT / 'retry_test_logs.csv').read_bytes())
    state['filename'] = 'retry_test_logs.csv'
    return state


def test_four_retries_get_four_second_resolution_bars():
    rows = _retry_data()['incidents']
    bars, ticks, span, labels = traffic_buckets(rows)
    assert len(bars) == 4
    assert [b['total'] for b in bars] == [1, 1, 1, 1]
    assert [b['failed'] for b in bars] == [1, 1, 1, 1]
    assert [t['label'] for t in ticks] == [
        '09:00:00', '09:00:05', '09:00:10', '09:00:15'
    ]
    assert 'November 20, 2026' in span
    assert '09:00:00–09:00:15' in span


def test_one_error_at_boundary_gets_one_bar_and_readable_tick():
    rows = read_csv('timestamp,request_id,status,error_code\n2026-11-20T09:00:00,r1,429,rate_limit_exceeded\n')['incidents']
    bars, ticks, span, labels = traffic_buckets(rows)
    assert len(bars) == 1
    assert bars[0] == {'total': 1, 'failed': 1}
    assert ticks == [{'left': 50.0, 'label': '09:00:00'}]


def test_normal_showcase_keeps_overview_buckets():
    rows = read_csv((ROOT / 'showcase_demo_logs.csv').read_bytes())['incidents']
    bars, ticks, span, labels = traffic_buckets(rows)
    assert len(bars) == 24
    assert sum(x['total'] for x in bars) == len(rows)
    assert sum(x['failed'] for x in bars) == sum(x['status'] >= 400 for x in rows)
    assert len(ticks) == 5


def test_all_429_donut_uses_orange_category_with_no_zero_arcs():
    state = _retry_data()
    data = make_ui_data(state['incidents'], state, '24h', 'sid')
    assert data['PARTS'][0]['count'] == '4'
    assert data['PARTS'][0]['color'] == '#F2561D'
    assert data['PARTS'][0]['pct'] == 100.0
    assert all(x['pct'] == 0 for x in data['PARTS'][1:])
    html = render_page(state, 'sid')
    assert 'var activeParts = PARTS.filter(function(p){return p.pct > 0;});' in html
    assert "setAttribute('stroke', activeParts[0].color)" in html
    assert '__PEAK_IDX__' not in html
    assert '09:00:05' in html
    assert '09:00:00–09:00:15' in html
    assert '1 request · 1 failed' in html
    assert 'tip.style.left=Math.max(width/2+margin' in html
