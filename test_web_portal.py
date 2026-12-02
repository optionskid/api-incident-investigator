"""End-to-end requests exercise the Python backend rather than a static mockup."""
import json
from fastapi.testclient import TestClient
from web_portal import app, DEFAULT, render_page

client = TestClient(app)


def test_original_template_structure_and_live_metrics():
    response = client.get('/?case=showcase')
    assert response.status_code == 200
    html = response.text
    assert 'class="shell"' in html
    assert 'class="kpi"' in html or 'var KPIS =' in html
    assert 'Rate-limit spikes and rapid retries observed' in html
    assert '48,212' not in html  # static template metrics must be replaced
    assert '112 accepted records' in html
    assert html.count('id="retries"') == 1
    assert html.count('id="retry-section"') == 1
    assert 'id="redaction"' in html
    assert 'class="report"' in html


def test_report_downloads_are_real():
    for kind, type_prefix in [('pdf','application/pdf'),('md','text/markdown'),('json','application/json')]:
        r = client.get('/report',params={'kind':kind,'case':'showcase'})
        assert r.status_code == 200
        assert r.headers['content-type'].startswith(type_prefix)
        if kind == 'pdf':
            assert r.content.startswith(b'%PDF')
        elif kind == 'md':
            assert 'Accepted requests: 112' in r.text
        else:
            data=json.loads(r.text)
            assert data['accepted_requests']==112
            assert data['failed_requests']==37


def test_upload_changes_live_metrics_and_download():
    body=b'timestamp,request_id,status,error_code\n2026-11-20T10:00:00,r1,200,\n2026-11-20T10:01:00,r2,429,rate_limit_exceeded\n'
    response=client.post('/upload', files={'file':('example.csv',body,'text/csv')},follow_redirects=True)
    assert response.status_code==200
    assert '2 accepted records' in response.text
    assert '1 API failures identified' in response.text
    sid=response.url.params.get('sid')
    report=client.get('/report',params={'kind':'json','sid':sid})
    data=report.json()
    assert data['accepted_requests']==2
    assert data['failed_requests']==1


def test_bad_upload_rejected_with_message():
    response=client.post('/upload', files={'file':('bad.csv',b'a,b,c\n1,2,3\n','text/csv')},follow_redirects=True)
    assert response.status_code==200
    assert 'Missing required CSV columns' in response.text


def test_time_filters_render_and_have_active_control():
    response=client.get('/?window=7d')
    assert response.status_code==200
    assert '"WINDOW":"7d"' in response.text
