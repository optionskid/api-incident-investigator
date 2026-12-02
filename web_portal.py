"""HTML-template frontend powered by the existing Python investigation engine.

Local demo only. Uploaded data must be synthetic: secret redaction is deliberately limited.
Uploads are kept as sanitized records in local process memory, not written to disk.
"""
from __future__ import annotations

import io
import gzip
import csv
import json
import math
import re
import secrets
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from html import escape
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Preformatted

from portal_logic import aggregate, chart_data, normalized_timestamp, read_csv, report_text, spike_ids
from investigation_core import investigate

BASE = Path(__file__).resolve().parent
app = FastAPI(title="API Incident Investigator — Local Portfolio Demo", docs_url=None, redoc_url=None)
TEMPLATE = (BASE / "reference_original.html").read_text(encoding="utf-8")
UPLOAD_SESSIONS: dict[str, dict] = {}
MAX_BYTES = 5 * 1024 * 1024

# Default demo is synthetic, shared only in this local process.
DEFAULT = read_csv((BASE / "showcase_demo_logs.csv").read_bytes())
DEFAULT["filename"] = "showcase_demo_logs.csv"
DEFAULT["case"] = "showcase"
BLACK_FRIDAY = read_csv((BASE / "northstar_black_friday_2026.csv.gz").read_bytes())
BLACK_FRIDAY["filename"] = "northstar_black_friday_2026.csv.gz"
BLACK_FRIDAY["case"] = "blackfriday"


def payload(sid: str | None, case: str = "blackfriday") -> dict:
    if sid and sid in UPLOAD_SESSIONS:
        return UPLOAD_SESSIONS[sid]
    return DEFAULT if case == "showcase" else BLACK_FRIDAY


def current_window(rows: list[dict], interval: str) -> list[dict]:
    if not rows:
        return []
    days = {"24h": 1, "7d": 7, "30d": 30}.get(interval, 1)
    maximum = max(normalized_timestamp(r["timestamp"]) for r in rows)
    cutoff = maximum - timedelta(days=days)
    return [r for r in rows if normalized_timestamp(r["timestamp"]) >= cutoff]


def strip_script_json(data: object) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def line_pts(values: list[float]) -> str:
    if not values:
        values = [0]
    # Retain the small 120 x 36 sparkline dimensions from the design template.
    n = len(values)
    m = max(values) or 1
    return " ".join(f"{round(120*i/max(n-1,1))},{round(30-24*v/m)}" for i, v in enumerate(values))


def traffic_buckets(rows: list[dict], n: int = 24) -> tuple[list[dict], list[dict], str, list[str]]:
    """Display exact request seconds for short sequences; use sampled buckets otherwise.

    Return traffic data, properly positioned axis ticks, timestamp range and the
    timestamp assigned to each bar. The chart must not repeat a minute-only label
    when distinct events are only five seconds apart.
    """
    if not rows:
        return ([{"total": 0, "failed": 0}], [], "No timestamped requests", ["—"])

    times = [normalized_timestamp(r["timestamp"]) for r in rows]
    left, right = min(times), max(times)
    duration = (right - left).total_seconds()
    if left.date() == right.date():
        range_label = (f"{left.strftime('%B %d, %Y')} · "
                       f"{left.strftime('%H:%M:%S')}–{right.strftime('%H:%M:%S')}")
    else:
        range_label = (f"{left.strftime('%b %d, %Y %H:%M')} – "
                       f"{right.strftime('%b %d, %Y %H:%M')}")
    range_label += " · Source timestamps (timezone unspecified unless supplied)"

    distinct_seconds = sorted({t.replace(microsecond=0) for t in times})
    if duration <= 120 and len(distinct_seconds) <= 12:
        # One bar per distinct observed second rather than 24 near-empty bins.
        positions = {time: i for i, time in enumerate(distinct_seconds)}
        buckets = [{"total": 0, "failed": 0} for _ in distinct_seconds]
        for row, time in zip(rows, times):
            b = buckets[positions[time.replace(microsecond=0)]]
            b["total"] += 1
            b["failed"] += int(row["status"] >= 400)
        labels = [t.strftime('%H:%M:%S') for t in distinct_seconds]
        ticks = [{"left": (i + 0.5) / len(buckets) * 100, "label": label}
                 for i, label in enumerate(labels)]
        return buckets, ticks, range_label, labels

    # Keep the original 24-bar overview for larger datasets.
    span = max(1, duration)
    buckets = [{"total": 0, "failed": 0} for _ in range(n)]
    for row, time in zip(rows, times):
        idx = min(n - 1, int((time - left).total_seconds() / span * n))
        buckets[idx]["total"] += 1
        buckets[idx]["failed"] += int(row["status"] >= 400)
    starts = [left + timedelta(seconds=span * i / n) for i in range(n)]
    fmt = '%H:%M:%S' if duration <= 120 else ('%H:%M' if duration < 86400 else '%b %d')
    labels = [t.strftime(fmt) for t in starts]
    indices = sorted({0, n // 4, n // 2, n * 3 // 4, n - 1})
    ticks = [{"left": (i + 0.5) / n * 100, "label": labels[i]} for i in indices]
    return buckets, ticks, range_label, labels



def make_ui_data(rows: list[dict], state: dict, interval: str, sid: str | None) -> dict:
    stats = aggregate(rows)
    chart = chart_data(rows)
    buckets, bar_ticks, bar_range, bucket_labels = traffic_buckets(rows)
    max_count = max((b["total"] for b in buckets), default=0) or 1
    req_values = [b["total"] for b in buckets]
    fail_values = [b["failed"] for b in buckets]
    hist = [b["total"] / max_count * 100 if b["total"] else 0 for b in buckets]
    fail_ratios = [b["failed"] / b["total"] * 100 if b["total"] else 0 for b in buckets]
    peak = max(range(len(buckets)), key=lambda i: buckets[i]["total"])
    palette = [
        ("Rate limited (429)", "#F2561D", lambda s: s == 429),
        ("Unauthorized (401)", "#6F63F5", lambda s: s == 401),
        ("Server errors (5xx)", "#14130F", lambda s: s >= 500),
        ("Other client errors", "#B9B3A7", lambda s: 400 <= s < 500 and s not in (401,429)),
    ]
    parts = []
    for label, color, fn in palette:
        count = sum(1 for r in rows if fn(r["status"]))
        parts.append({"label": label, "count": f"{count:,}", "pct": round(count/stats["failed"]*100, 2) if stats["failed"] else 0, "color": color})
    trend = [b["total"] for b in buckets]
    kpis = [
        {"label":"Total requests", "value":f"{stats['total']:,}", "color":"var(--ink)", "stroke":"#6B665C", "pts":line_pts(trend)},
        {"label":"Failed requests", "value":f"{stats['failed']:,}", "color":"var(--fail-text)", "stroke":"#F2561D", "pts":line_pts(fail_values)},
        {"label":"Failure rate", "value":f"{stats['rate']:.1f}%", "color":"var(--ink)", "stroke":"#F2561D", "pts":line_pts([100*x/max(y,1) for x,y in zip(fail_values,req_values)])},
        {"label":"p95 latency", "value":(f"{stats['p95_latency_ms']/1000:.2f} s" if stats['p95_latency_ms'] is not None else "N/A"), "color":"var(--ink)", "stroke":"#6F63F5", "pts":line_pts([float(r['latency_ms']) for r in rows[-24:] if str(r.get('latency_ms','')).replace('.','',1).isdigit()] or [0])}
    ]
    heat = chart.get("heatmap")
    heat_rows = []
    heat_labels = []
    if heat:
        # Preserve the template's 30 cells per endpoint, filled using actual counts.
        heat_labels = heat["x"]
        for index, name in enumerate(heat["y"]):
            values = heat["z"][index]
            if len(values) > 30:
                # Fold long histories into 30 evenly spaced, non-overlapping buckets.
                merged = [sum(values[math.floor(i*len(values)/30):math.floor((i+1)*len(values)/30)]) for i in range(30)]
                values = merged
            else:
                values = values + [0] * (30 - len(values))
            heat_rows.append({"name":name, "values":values})
    # Combine adjacent anomalous minutes into incident windows rather than
    # filling the sidebar with 7 different minutes from the same event.
    groups = []
    for minute, count in sorted(stats["spikes"].items()):
        dt = normalized_timestamp(minute)
        if groups and (dt - groups[-1][-1][0]).total_seconds() == 60:
            groups[-1].append((dt, count))
        else:
            groups.append([(dt,count)])
    spikes = []
    for group in sorted(groups, key=lambda g: -sum(x[1] for x in g))[:5]:
        start, end = group[0][0], group[-1][0]
        high = max(x[1] for x in group) >= stats['spike_threshold'] * 2
        label = start.strftime('%H:%M') if start == end else f"{start:%H:%M} to {end:%H:%M}"
        spikes.append({"window":label, "severity":"Elevated" if high else "Watch",
                       "bg":"#FAD4D0" if high else "#FFE9D6", "fg":"#991B1B" if high else "#9A3412",
                       "peak":f"{max(x[1] for x in group):,} / min", "hits":f"{sum(x[1] for x in group):,}",
                       "mult":"N/A", "ids_count":sum(x[1] for x in group)})
    grouped = defaultdict(list)
    for item in chart.get("timelines", []):
        grouped[item["operation_id"]].append(item)
    retries = []
    for op, items in sorted(grouped.items(),key=lambda kv:(not kv[0].startswith('chain_'),kv[0]))[:4]:
        items.sort(key=lambda x:x["seconds"])
        seq = [(str(x["status"]), x["seconds"]) for x in items]
        storm = op in stats["retries"]
        if any(x["status"] == 401 for x in items[1:]):
            verdict, bg, fg = "Authentication retries", "#E4E1FF", "#3730A3"
        elif storm:
            verdict, bg, fg = "Rapid retry sequence", "#FAD4D0", "#991B1B"
        elif len(items) > 2 and items[2]["seconds"] - items[1]["seconds"] > items[1]["seconds"] - items[0]["seconds"]:
            verdict, bg, fg = "Increasing retry intervals", "#D7F0E3", "#14663F"
        elif len(items) >= 3 and max((items[i+1]["seconds"]-items[i]["seconds"] for i in range(len(items)-1)),default=0) < 3:
            verdict, bg, fg = "Fixed-interval attempts", "#FFE9D6", "#9A3412"
        else:
            verdict, bg, fg = "Repeated attempts", "#FFE9D6", "#9A3412"
        corresponding = next((r.get("endpoint","") for r in rows if r.get("operation_id") == op), "")
        retries.append({"id":op, "endpoint":corresponding or "Endpoint not supplied", "verdict":verdict, "bg":bg, "fg":fg, "attempts":seq})
    ax_max = max(5, math.ceil(max((x[1] for r in retries for x in r["attempts"]), default=5)))
    top_spike = max(stats["spikes"].items(),key=lambda item:item[1]) if stats["spikes"] else None
    if top_spike:
        if stats["retries"]:
            headline = "A rate-limit spike at " + top_spike[0].split("T")[-1] + " and repeated API attempts were detected."
        else:
            headline = "A rate-limit spike at " + top_spike[0].split("T")[-1] + " requires investigation."
        lede = (f"{top_spike[1]} matching HTTP 429 responses occurred in one minute. "
                "Inspect rate limits, token usage, and retry behavior before determining root cause.")
    elif stats["failed"]:
        headline = f"{stats['failed']:,} API failures identified in uploaded logs."
        lede = "Investigate the affected request IDs and error types. These findings do not establish a root cause."
    else:
        headline = "No HTTP failures detected in these logs."
        lede = "Review the selected synthetic dataset and validate its coverage before drawing conclusions."
    if stats["spikes"] and stats["retries"]:
        report_head = "Rate-limit spikes and rapid retries observed"
    elif stats["spikes"]:
        report_head = "Concentrated rate-limit errors identified"
    elif stats["retries"]:
        report_head = "Rapid retry sequences require investigation"
    elif stats["failed"]:
        report_head = "API failures grouped for investigation"
    else:
        report_head = "Investigation summary ready"
    if stats["failed"]:
        report_description = (f"Analyzed {stats['total']:,} synthetic requests and identified {stats['failed']:,} HTTP failures "
                              f"({stats['rate']:.1f}%). Findings include request IDs and recommended checks; causes are unconfirmed.")
    else:
        report_description = f"Analyzed {stats['total']:,} synthetic requests. No HTTP failures were detected."
    next_steps = ["Check request IDs, timestamps and affected error types before deciding on a root cause.",
                  "For 429 rate-limit errors, inspect limits and use bounded exponential backoff with jitter.",
                  "For repeated operations, verify retry intervals and avoid retrying authentication failures without fixing credentials."]
    if state.get("case") == "blackfriday":
        # Every number in this synthetic case comes from parsed CSV records.
        affected = stats["affected_sessions"] or 0
        recovered = stats["observed_recoveries"] or 0
        no_later = stats["no_later_success"] or 0
        r429 = stats["status_counts"].get(429, 0)
        r503 = stats["status_counts"].get(503, 0)
        headline = f"Black Friday: {affected:,} shopper sessions affected by AI assistant failures."
        lede = (f"NorthStar Electronics, a fictional retailer: {stats['total']:,} API attempts, "
                f"{stats['failed']:,} failures ({stats['rate']:.1f}%). "
                f"HTTP 429: {r429:,}; HTTP 503: {r503:,}. All data is synthetic.")
        report_head = "Black Friday shopping assistant: enterprise incident investigation"
        report_description = (f"The synthetic NorthStar Electronics logs show {stats['total']:,} API attempts "
            f"with {stats['failed']:,} failures. {affected:,} distinct pseudonymous shopper sessions "
            f"experienced at least one failure. {recovered:,} had a later successful response; "
            f"{no_later:,} had no later success observed in this log window. Cause remains unconfirmed.")
        next_steps = [
            "Verify rate-limit and token usage against agreed project limits; inspect request IDs and timestamps.",
            "Investigate retry intervals, bound concurrency, and use exponential backoff with jitter for retryable errors.",
            "Coordinate an incident update, check service status, and consider a customer-facing fallback experience."
        ]
    return {"KPIS":kpis, "REQS":hist, "FAIL_PCT":fail_ratios, "PARTS":parts, "HEAT_ROWS":heat_rows,
            "SPIKES":spikes, "RETRIES":retries, "AXIS_MAX":ax_max,
            "PEAK_IDX":peak, "BAR_TICKS":bar_ticks, "BAR_RANGE":bar_range, "peak_label":bucket_labels[peak], "peak_total":buckets[peak]["total"], "peak_failed":buckets[peak]["failed"],
            "TOTAL":stats['total'], "FAILED":stats['failed'], "REDACTED":state.get('redacted_fields',0),
            "REJECTED":len(state.get('invalid_rows',[])), "RETRY_COMPLETE":stats['retry_metadata_complete'],
            "HEAT_PRESENT":bool(heat_rows), "HEAT_LABELS":([heat_labels[min(len(heat_labels)-1, round(i*(len(heat_labels)-1)/3))] for i in range(4)] if heat_labels else ["—"]*4), "HEADLINE":headline, "LEDE":lede, "REPORT_HEAD":report_head,
            "REPORT_DESCRIPTION":report_description, "NEXT_STEPS":next_steps,
            "FILE":state.get('filename', 'synthetic.csv'), "SID":sid or '', "WINDOW":interval,
            "CASE":state.get('case','upload'),
            "AFFECTED_SESSIONS":stats.get('affected_sessions'),
            "OBSERVED_RECOVERIES":stats.get('observed_recoveries'),
            "NO_LATER_SUCCESS":stats.get('no_later_success'),
            "R429":stats['status_counts'].get(429,0),
            "R503":stats['status_counts'].get(503,0),
            "SPIKE_THRESHOLD":stats['spike_threshold'],
            "SEARCH": [],
            "STATUS":str(stats['failed']), "LATENCY_COVERAGE":stats['latency_coverage']}


def replace_one(doc: str, old: str, new: str, label: str) -> str:
    if old not in doc:
        raise AssertionError(f"HTML template anchor changed: {label}")
    return doc.replace(old, new, 1)


def regex_replace_one(doc: str, pattern: str, repl: str, label: str) -> str:
    next_doc, count = re.subn(pattern, lambda _: repl, doc, count=1, flags=re.S)
    if count != 1:
        raise AssertionError(f"HTML template token not found: {label}")
    return next_doc


def render_page(state: dict, sid: str|None, interval: str = '24h', error: str = '') -> str:
    rows = current_window(state['incidents'], interval)
    d = make_ui_data(rows, state, interval, sid)
    doc = TEMPLATE
    # Preserve the design template CSS, DOM tree, spacing, and fonts; replace static sample data.
    doc = replace_one(doc, '<div class="file-chip"><span class="dot" style="background:var(--ok)"></span><span class="mono">api_logs_2026-11-21.csv</span><span>48,212 rows, credentials redacted</span></div>',
                      f'<div class="file-chip"><span class="dot" style="background:var(--ok)"></span><span class="mono">{escape(d["FILE"])}</span><span>{d["TOTAL"]:,} accepted records · {d["REDACTED"]} fields sanitized</span></div>', 'filename chip')
    doc = replace_one(doc, "A rate-limit spike at 14:11 UTC caused 37% of the day's failures.", escape(d['HEADLINE']), 'hero headline')
    doc = replace_one(doc, '2,560 requests were rejected across two windows. Most affected clients retried at a fixed interval, which kept pressure on the limit and prolonged the spike.',
                      escape(d['LEDE']), 'hero description')
    if d["CASE"] == "blackfriday":
        # New impact strip follows the exact original shell/hero/card spacing.
        impact_html = f'''<section class="bf-impact" id="customer-impact" aria-label="Synthetic customer impact">
          <div class="bf-impact-header"><strong>NorthStar Electronics · Black Friday, November 27, 2026</strong><span>FICTIONAL ENTERPRISE ESCALATION · SYNTHETIC DATA</span></div>
          <div class="bf-quote">“Our shopping assistant is returning errors while customers compare Black Friday deals. We estimate more than 10,000 shopper sessions are affected. Please help us identify what is happening and what we should investigate next.” <span>— Simulated support ticket</span></div>
          <div class="bf-impact-grid">
            <div><span>Affected shopper sessions</span><strong>{d['AFFECTED_SESSIONS']:,}</strong><small>Distinct synthetic session IDs with 1+ failed calls</small></div>
            <div><span>Later success observed</span><strong>{d['OBSERVED_RECOVERIES']:,}</strong><small>Successful API call after the session’s last failure</small></div>
            <div><span>No later success observed</span><strong>{d['NO_LATER_SUCCESS']:,}</strong><small>Not proof of continuing customer impact</small></div>
            <div><span>HTTP 429 / HTTP 503</span><strong>{d['R429']:,} / {d['R503']:,}</strong><small>Rate limited / service unavailable</small></div>
          </div>
        </section>'''
        doc = replace_one(doc, '<section class="row" id="kpis"></section>',
                          impact_html + '\n  <section class="row" id="kpis"></section>', 'customer impact card')
    doc = replace_one(doc, '<span class="mono" style="color:#E2DFFF">INC-2026-1121</span>',
                      '<span class="mono" style="color:#E2DFFF">SYNTHETIC INCIDENT</span>', 'report id')
    doc = replace_one(doc, '<span class="pill" style="background:#fff;color:var(--ink)">Severity 2</span>',
                      '<span class="pill" style="background:#fff;color:var(--ink)">Preliminary analysis</span>', 'severity badge')
    doc = replace_one(doc, 'Rate-limit spike amplified by fixed-interval retries', escape(d['REPORT_HEAD']), 'report title')
    doc = replace_one(doc, 'Between 14:11 and 14:23 UTC, 2,560 requests were rate limited after volume rose to 12 times baseline. Most affected clients retried at a fixed 0.5 s interval, which kept pressure on the limit and extended the spike.',
                      escape(d['REPORT_DESCRIPTION']), 'report summary')
    original_steps = ['Add exponential backoff with jitter to client retries.',
                      'Stop retrying 401 responses; they cannot succeed without new credentials.',
                      'Smooth batch traffic or request a higher rate-limit tier.']
    for old, new in zip(original_steps, d['NEXT_STEPS']):
        doc = replace_one(doc, old, escape(new), 'step')
    doc = replace_one(doc, '<div class="sub">Share of 6,931 failed requests</div>',
                      f'<div class="sub">Share of {d["FAILED"]:,} failed requests</div>', 'failure breakdown caption')
    doc = replace_one(doc, '<div class="donut-center"><div style="font-family:var(--font-display);font-size:30px;font-weight:600;letter-spacing:-0.02em;line-height:1">6,931</div>',
                      f'<div class="donut-center"><div style="font-family:var(--font-display);font-size:30px;font-weight:600;letter-spacing:-0.02em;line-height:1">{d["FAILED"]:,}</div>', 'donut label')
    doc = replace_one(doc, 'Traffic and failures by hour', 'Traffic and failures by interval', 'traffic title')
    doc = replace_one(doc, 'UTC, 24 hour window', escape(d['BAR_RANGE']), 'traffic subtitle')
    doc = replace_one(doc, '<div class="tip">14:00 &middot; 4,650 requests &middot; 2,900 failed (62%)</div>',
                      '<div class="tip">' + escape(d['peak_label']) + ' · ' + str(d['peak_total']) + (' request' if d['peak_total'] == 1 else ' requests') + ' · ' + str(d['peak_failed']) + ' failed</div>', 'peak label')
    doc = replace_one(doc, '<div class="h3">Rate-limit heatmap</div><div class="sub">429 responses per minute and endpoint, 14:00 to 14:29 UTC</div>',
                      '<div class="h3">Rate-limit heatmap</div><div class="sub">429 responses by endpoint and time bucket</div>', 'heat caption')
    doc = replace_one(doc, '<div><div class="h3">Detected spikes</div><div class="sub">Minutes above the rolling mean plus three standard deviations (170 requests per minute)</div></div>',
                      f'<div><div class="h3">Detected spikes</div><div class="sub">Contextual demo threshold: {d["SPIKE_THRESHOLD"]:,} rate-limit errors per minute</div></div>', 'spike caption')
    doc = replace_one(doc, 'Each dot is one attempt, placed by seconds since the first call. Tight clusters mean no backoff.',
                      'Each dot is an observed attempt, placed by elapsed seconds from the first call.', 'retry caption')
    doc = replace_one(doc, 'Secrets are masked before any analysis runs',
                      'Limited redaction of recognizable secret patterns; synthetic input only', 'redaction caption')
    doc = replace_one(doc, '<div><b>11</b><span>API keys</span></div>', f'<div><b>{d["REDACTED"]}</b><span>Sanitized fields</span></div>', 'sanitized fields')
    doc = replace_one(doc, '<div><b>6</b><span>Tokens</span></div>', f'<div><b>{d["REJECTED"]}</b><span>Rejected rows</span></div>', 'rejected rows')
    doc = replace_one(doc, '<div><b>4</b><span>Emails</span></div>', f'<div><b>{d["TOTAL"]}</b><span>Accepted rows</span></div>', 'accepted rows')
    doc = replace_one(doc, 'Reports contain redacted evidence only.', 'Reports use sanitized evidence. Synthetic demo only.', 'report footer')
    doc = replace_one(doc, '<div>contact: <span class="bar-redact" style="width:100px"></span></div>', '<div>contact: <span class="bar-redact" style="width:100px"></span></div>', 'illustrative masking example')
    doc = replace_one(doc, '<div class="log">', '<div class="sub" style="font-size:11px;margin-top:14px">Illustrative formats — not a tally of this file</div>\n      <div class="log">', 'log example caption')
    doc = replace_one(doc, '<button type="button" class="btn btn-primary">Generate incident report</button>',
                      f'<button type="button" class="btn btn-primary" onclick="location.href=\'/report?kind=pdf&amp;sid={escape(d["SID"])}&amp;window={interval}&amp;case={d['CASE']}\'">Generate incident report</button>', 'generate button')
    doc = replace_one(doc, '<button type="button" class="btn btn-secondary">Upload new logs</button>',
                      '<button type="button" class="btn btn-secondary" onclick="document.getElementById(\'uploadInput\').click()">Upload new logs</button>', 'upload button')
    for name, kind in [('PDF summary','pdf'),('Markdown for tickets','md'),('Raw evidence','json')]:
        marker = '<button type="button" class="dl ' + ('solid' if kind=='pdf' else 'ghost') + '"><span>' + name + '</span>'
        doc = replace_one(doc, marker, f'<button type="button" onclick="location.href=\'/report?kind={kind}&amp;sid={escape(d["SID"])}&amp;window={interval}&amp;case={d['CASE']}\'" class="dl ' + ('solid' if kind=='pdf' else 'ghost') + '"><span>' + name + '</span>', f'{kind} download')
    doc = replace_one(doc, 'No real customer logs are stored.', 'Uploads are sanitized in memory; use synthetic logs only.', 'safety note')
    doc = replace_one(doc, '<section class="hero">', '<div id="search-results" class="search-results" hidden></div>\n  <section class="hero" id="investigate">', 'hero anchor')
    doc = replace_one(doc, '<section class="row">\n    <div class="card col-2">\n      <div style="display:flex;flex-wrap:wrap;align-items:flex-start;justify-content:space-between;gap:12px">\n        <div><div class="h3">Rate-limit heatmap</div>',
                      '<section class="row" id="rate-limits">\n    <div class="card col-2">\n      <div style="display:flex;flex-wrap:wrap;align-items:flex-start;justify-content:space-between;gap:12px">\n        <div><div class="h3">Rate-limit heatmap</div>', 'rate anchor')
    doc = replace_one(doc, '<section class="row">\n    <div class="card col-2">\n      <div class="h3">Retry sequences</div>',
                      '<section class="row" id="retry-section">\n    <div class="card col-2">\n      <div class="h3">Retry sequences</div>', 'retry anchor')
    doc = replace_one(doc, '<div class="card col-1">\n      <div class="h3">Credential redaction</div>',
                      '<div class="card col-1" id="redaction">\n      <div class="h3">Credential redaction</div>', 'redaction anchor')
    doc = replace_one(doc, '<section class="report">', '<section class="report" id="reports">', 'report anchor')
    case_controls = ('''<div class="case-switch" aria-label="Synthetic demonstration scenario">
    <a href="/?case=blackfriday" class="bf-tab ''' + ('selected' if d['CASE']=='blackfriday' else '') + '''">Black Friday case</a>
    <a href="/?case=showcase" class="bf-tab ''' + ('selected' if d['CASE']=='showcase' else '') + '''">Technical demo</a>
    </div>''')
    doc = replace_one(doc, '<div class="seg"><button type="button" class="on">24 h</button>',
                      case_controls + '\n    <div class="seg"><button type="button" class="on">24 h</button>', 'scenario toggle')
    if d["CASE"] == 'blackfriday':
        # Timeline is explicitly written as evidence vs investigation, not a proven cause.
        timing = '''<section class="bf-timeline card" id="incident-timeline">
          <div class="h3">Black Friday investigation timeline <span class="bf-mini">SIMULATED · NOV 27, 2026</span></div>
          <div class="bf-events">
            <div><b>09:00</b><strong>Pre-spike traffic</strong><span>Initial shopping assistant requests in the synthetic log window</span></div>
            <div><b>09:11</b><strong>First failure window</strong><span>Elevated HTTP 429 and 503 activity begins; investigate limits and service status</span></div>
            <div><b>09:13</b><strong>Repeated attempts</strong><span>Same-operation retries appear in request evidence; causation unconfirmed</span></div>
            <div><b>09:38</b><strong>Second failure window</strong><span>Another cluster of rate-limit responses appears</span></div>
            <div><b>10:35+</b><strong>Later successes</strong><span>Some previously affected sessions subsequently receive successful responses</span></div>
          </div>
        </section>'''
        doc = replace_one(doc, '<section class="row" id="retry-section">',
                          timing + '\n  <section class="row" id="retry-section">', 'incident timeline card')

    # Upload form and possible validation error: no upload widget above the hero (unlike Streamlit prototype).
    hidden = f'''<form id="uploadForm" method="post" action="/upload" enctype="multipart/form-data" hidden>
    <input id="uploadInput" type="file" name="file" accept=".csv,.gz,text/csv,application/gzip" onchange="document.getElementById('uploadForm').submit()" />
    </form>
    {('<div class="upload-error" role="alert">' + escape(error) + '</div>') if error else ''}
    '''
    doc = replace_one(doc, '</main>', hidden + '</main>', 'upload form')
    # Replace original hardcoded arrays with live Python-derived data, preserving original JS styling.
    replacements = [('KPIS', r'var KPIS = \[.*?\];', d['KPIS']),
                    ('REQS', r'var REQS = \[.*?\];', d['REQS']),
                    ('PARTS', r'var PARTS = \[.*?\];', d['PARTS']),
                    ('HEAT_PALETTE', r'var HEAT_PALETTE = \[.*?\];', ['#EFEBE4','#FBD9C6','#F7B08A','#F2561D','#8F2B0A']),
                    ('HEAT_ROWS', r'var HEAT_ROWS = \[.*?\];', d['HEAT_ROWS']),
                    ('SPIKES', r'var SPIKES = \[.*?\];', d['SPIKES']),
                    ('RETRIES', r'var RETRIES = \[.*?\];', d['RETRIES'])]
    for label, pattern, values in replacements:
        doc = regex_replace_one(doc, pattern, 'var ' + label + ' = ' + strip_script_json(values) + ';', label)
    doc = replace_one(doc, '''var C = 2 * Math.PI * 54, cum = 0;
$('segs').insertAdjacentHTML('beforeend', PARTS.map(function (p) {
  var len = p.pct / 100 * C;
  var out = '<circle cx="70" cy="70" r="54" stroke="' + p.color + '" stroke-dasharray="' + (len - 3).toFixed(1) + ' ' + C.toFixed(1) + '" stroke-dashoffset="' + (-cum).toFixed(1) + '"/>';
  cum += len;
  return out;
}).join(''));''', '''var C = 2 * Math.PI * 54, cum = 0;
var activeParts = PARTS.filter(function(p){return p.pct > 0;});
if (activeParts.length === 1) {
  // At 100%, use a solid, category-colored ring. Zero-percent segments
  // previously produced invalid negative SVG dashes that hid the real color.
  $('segs').querySelector('circle').setAttribute('stroke', activeParts[0].color);
} else if(activeParts.length > 1) {
  $('segs').insertAdjacentHTML('beforeend', activeParts.map(function (p) {
    var len = p.pct / 100 * C;
    var out = '<circle cx="70" cy="70" r="54" stroke="' + p.color + '" stroke-dasharray="' + Math.max(0,len - 3).toFixed(1) + ' ' + C.toFixed(1) + '" stroke-dashoffset="' + (-cum).toFixed(1) + '"/>';
    cum += len;
    return out;
  }).join(''));
}''', 'donut zero-percent and 100-percent rendering')
    doc = replace_one(doc, 'var CODE_STYLE = {', 'var CODE_STYLE = {', 'style marker')
    doc = replace_one(doc, "  '401': { bg: '#6F63F5', fg: '#FFFFFF' }", """  '401': { bg: '#6F63F5', fg: '#FFFFFF' },
  '403': { bg: '#6F63F5', fg: '#FFFFFF' },
  '500': { bg: '#14130F', fg: '#FFFFFF' }""", 'code style 500')
    # Remove static 14:00 chart peak logic, use computed values.
    doc = replace_one(doc, "var bg = i === 14 ? '#B8B0F0' : '#D9D5F2';", f"var bg = i === {d['PEAK_IDX']} ? '#B8B0F0' : '#D9D5F2';", 'bar shade')
    doc = replace_one(doc, 'var fh = i === 14 ? 62 : 9;', 'var fh = FAIL_PCT[i] || 0;', 'bar error rate')
    # Replace static heatmap gradient algorithm with actual per-bucket values.
    old_heat = '''    var lvl = 0;
    if (c >= 11 && c <= 16) lvl = Math.max(0, r.s1 - ((c === 11 || c === 16) ? 1 : 0));
    else if (c >= 21 && c <= 23) lvl = Math.max(0, r.s2 - ((c === 21 || c === 23) ? 1 : 0));
    else if ((c * 7 + ri * 3) % 11 === 0) lvl = 1;'''
    doc = replace_one(doc, old_heat, '''    var amount = (r.values || [])[c] || 0;
    var lvl = amount === 0 ? 0 : Math.max(1, Math.min(4, Math.ceil(amount / Math.max(1, HEAT_MAX) * 4)));''', 'heatmap data')
    doc = replace_one(doc,
        "<div><small>Vs baseline</small><b>' + s.mult + '</b></div>",
        "<div><small>Request IDs</small><b>' + s.ids_count || 0 + '</b></div>",
        'spike counts')
    doc = replace_one(doc, "[0, 1, 2, 3, 4, 5].map(function (s)", "[0, 1, 2, 3, 4, 5].map(function (n) { var s=n * AXIS_MAX / 5; return s; }).map(function (s)", 'retry tick scale')
    doc = replace_one(doc, '(s / 5 * 100)', '(s / AXIS_MAX * 100)', 'retry tick positions')
    doc = replace_one(doc, "s + 's</span>'", "(Math.round(s*10)/10) + 's</span>'", 'retry tick text')
    doc = replace_one(doc, "var st = CODE_STYLE[a[0]];", "var st = CODE_STYLE[a[0]] || CODE_STYLE['500'];", 'unknown status fallback')
    doc = replace_one(doc, '(a[1] / 5 * 100)', '(a[1] / AXIS_MAX * 100)', 'retry marker position')
    doc = replace_one(doc, '<div class="sub">Secrets are masked before any analysis runs</div>', '<div class="sub">Limited redaction of recognizable secret patterns; synthetic input only</div>', 'redaction mention') if False else doc
    # Runtime variables and UX behavior (search, nav, time filtering) within original styling.
    prelude = '''var LIVE_STATE = __RUNTIME_STATE__;
var FAIL_PCT = LIVE_STATE.FAIL_PCT;
var AXIS_MAX = LIVE_STATE.AXIS_MAX;
var HEAT_MAX = Math.max(1, ...HEAT_ROWS.flatMap(r => r.values || []));
var qBase = '?sid=' + encodeURIComponent(LIVE_STATE.SID) + '&case=' + encodeURIComponent(LIVE_STATE.CASE) + '&window=';
'''.replace('__RUNTIME_STATE__', strip_script_json({k:d[k] for k in ['FAIL_PCT','AXIS_MAX','BAR_TICKS','HEAT_LABELS','SID','WINDOW','CASE','SEARCH','HEAT_PRESENT','RETRY_COMPLETE']}))
    doc = replace_one(doc, '/* ---------- Rendering ---------- */', prelude + '\n/* ---------- Rendering ---------- */', 'data prelude')
    # Original chart labels are hardcoded, replace with live text after render.
    script = '''
// Small functional additions without modifying the reference layout.
(function(){
  const L = LIVE_STATE;
  // Place axis labels precisely at their corresponding bar centres.
  const axis = document.querySelector('.axis');
  if(axis){
    axis.replaceChildren();
    (L.BAR_TICKS || []).forEach((tick)=>{
      const el=document.createElement('span');
      el.textContent=tick.label;
      el.style.left=tick.left+'%';
      el.style.transform='translateX(-50%)';
      axis.appendChild(el);
    });
  }
  // Clamp the peak tooltip inside the visible chart for edge-case datasets.
  const tip = document.querySelector('.tip');
  const chartArea = document.querySelector('.hours');
  const placeTip = ()=>{
    if(!tip || !chartArea)return;
    const available=chartArea.clientWidth;
    const width=tip.getBoundingClientRect().width;
    const ideal=(__PEAK_IDX__ + 0.5) / REQS.length * available;
    const margin=8;
    tip.style.left=Math.max(width/2+margin,Math.min(ideal,available-width/2-margin))+'px';
  };
  requestAnimationFrame(placeTip);
  window.addEventListener('resize',placeTip);
  document.querySelector('.seg').querySelectorAll('button').forEach((btn,i)=>{
    const key=['24h','7d','30d'][i];
    btn.classList.toggle('on',key===L.WINDOW);
    btn.addEventListener('click',()=>{location.href=qBase+key;});
  });
  document.querySelectorAll('.nav button').forEach((b,i)=>b.addEventListener('click',()=>{document.getElementById(['investigate','rate-limits','retry-section','redaction','reports'][i]).scrollIntoView({behavior:'smooth',block:'start'});}));
  const input=document.querySelector('.search input');
  const results=document.getElementById('search-results');
  if(input && results){
    let searchTimer, searchVersion=0;
    const find=()=>{
      const q=input.value.trim().toLowerCase();
      const version=++searchVersion;
      clearTimeout(searchTimer);
      if(!q){ results.hidden=true;return; }
      searchTimer=setTimeout(async()=>{
        try {
          const params=new URLSearchParams({q:q, sid:L.SID||'',case:L.CASE,window:L.WINDOW});
          const response=await fetch('/search?'+params.toString());
          if(!response.ok)throw new Error('Search request failed');
          const data=await response.json();
          if(version!==searchVersion)return;
          results.replaceChildren();
          const cap=document.createElement('div');
          cap.textContent=data.total ? data.total.toLocaleString()+' matching sanitized requests (first 12 shown)' : 'No matching requests found';
          cap.style.cssText='font-weight:600;margin-bottom:10px';results.appendChild(cap);
          data.matches.forEach(r=>{const el=document.createElement('div');el.textContent=r.id+' · HTTP '+r.status+' · '+r.endpoint;el.className='search-item';results.appendChild(el);});
          results.hidden=false;
        }catch(e){if(version===searchVersion){results.textContent='Search unavailable';results.hidden=false;}}
      },220);
    };
    input.addEventListener('input',find);
    document.addEventListener('keydown',e=>{if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){e.preventDefault();input.focus();}if(e.key==='Escape')results.hidden=true;});
  }
  if(!L.HEAT_PRESENT){
    const heat=document.getElementById('heat');
    if(heat){heat.innerHTML='<div class="sub">No endpoint-level data is available for this file.</div>';}
  }
  if(!RETRIES.length){
    const retries=document.getElementById('retries');
    if(retries)retries.innerHTML='<div class="sub" style="margin-top:20px">Retry timelines require operation IDs and attempt numbers. Missing records do not prove retries were absent.</div>';
  }
  if(!SPIKES.length){const spikes=document.getElementById('spikes');if(spikes)spikes.innerHTML='<div class="sub">No matching four-per-minute spike found in the selected records.</div>';}
  document.querySelectorAll('.heat-row + .heat-row').length;
  const heatTicks=document.querySelectorAll('.heat-row[style*="margin-top"] span');
  heatTicks.forEach((el,i)=>{if(L.HEAT_LABELS && L.HEAT_LABELS[i]) el.textContent=L.HEAT_LABELS[i];});
})();
'''
    script = script.replace('__PEAK_IDX__', str(d['PEAK_IDX']))
    doc = replace_one(doc, '</script>\n</body>', script + '</script>\n</body>', 'ux script')
    # Extra CSS is scoped to small usability features; original design tokens remain unchanged.
    doc = replace_one(doc, '</style>', '''
.bf-impact{padding:22px 26px;border:1px solid var(--line);background:#fff;border-radius:var(--radius)}
.bf-impact-header{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:10px}
.bf-impact-header strong{font-family:var(--font-display);font-size:18px}
.bf-impact-header span{font-family:var(--font-mono);font-size:10px;color:#9A3412;letter-spacing:.04em}
.bf-quote{font-size:13px;color:var(--body);line-height:1.65;max-width:100ch;border-left:3px solid var(--fail);padding-left:14px;margin:12px 0 20px}
.bf-quote span{color:var(--muted);font-size:11px}
.bf-impact-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}
.bf-impact-grid>div{display:flex;flex-direction:column;gap:5px;border-radius:12px;background:var(--bg);padding:15px}
.bf-impact-grid span{font-size:12px;color:var(--body)}
.bf-impact-grid strong{font-family:var(--font-display);font-size:28px;letter-spacing:-.02em;white-space:nowrap}
.bf-impact-grid small{font-size:11px;color:var(--muted);line-height:1.4}
.case-switch{display:flex;flex-wrap:wrap;gap:4px;padding:4px;border-radius:12px;background:#E9E5DC}
.bf-tab{font-size:12px;color:var(--body);text-decoration:none;padding:10px 12px;border-radius:9px;white-space:nowrap}
.bf-tab.selected{background:white;color:var(--accent);font-weight:700}
.bf-timeline{padding:25px 28px}
.bf-mini{font-family:var(--font-mono);font-size:10px;letter-spacing:.05em;color:var(--muted);font-weight:400;margin-left:10px}
.bf-events{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:14px;margin-top:19px}
.bf-events>div{display:flex;flex-direction:column;border-top:3px solid var(--line);padding-top:12px;gap:8px}
.bf-events b{font-family:var(--font-mono);color:var(--fail-text);font-size:14px}
.bf-events strong{font-size:13px}
.bf-events span{font-size:12px;color:var(--body)}
@media(max-width:850px){.bf-impact-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.bf-events{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:480px){.bf-impact-grid,.bf-events{grid-template-columns:1fr}}
html{scroll-behavior:smooth}
.search-results{padding:16px 20px;border-radius:14px;background:white;border:1px solid var(--line);box-shadow:0 12px 28px #14130f12;max-width:520px}
.search-results[hidden]{display:none}
.search-item{font-family:var(--font-mono);font-size:12px;border-top:1px solid var(--line);padding:9px 0;word-break:break-word}
.upload-error{padding:14px;border-radius:12px;background:#FFF0E9;color:#9A3412}
.tip{max-width:calc(100% - 16px);text-align:center} .axis span{white-space:nowrap}
@media(max-width:720px){.side{flex-basis:100%;padding:15px;border-right:0;border-bottom:1px solid var(--line)}.main{padding:20px 16px 40px}.card{padding:20px}.report{padding:25px}.tip{font-size:10px}}
</style>''', 'extra style')
    return doc


@app.get('/', response_class=HTMLResponse)
def home(request: Request, sid: str = '', window: str = '24h', error: str = '', case: str = 'blackfriday'):
    if window not in ('24h','7d','30d'): window = '24h'
    return HTMLResponse(render_page(payload(sid, case), sid if sid in UPLOAD_SESSIONS else None, window, error))


@app.post('/upload')
async def upload(file: UploadFile = File(...)):
    if not file.filename or not file.filename.lower().endswith(('.csv','.csv.gz')):
        return RedirectResponse('/?error=Please+select+a+synthetic+CSV+or+CSV.GZ+file', status_code=303)
    data = await file.read(MAX_BYTES+1)
    if len(data) > MAX_BYTES:
        return RedirectResponse('/?error=CSV+exceeds+the+5MB+demo+upload+limit', status_code=303)
    try:
        state = read_csv(data)
        state['filename'] = Path(file.filename).name[:100]
        state['case'] = 'upload'
    except (UnicodeError, ValueError, csv.Error, OSError) as exc:
        return RedirectResponse('/?error=' + quote(str(exc)), status_code=303)
    if len(UPLOAD_SESSIONS) >= 15:
        UPLOAD_SESSIONS.pop(next(iter(UPLOAD_SESSIONS)))
    sid = secrets.token_urlsafe(16)
    UPLOAD_SESSIONS[sid] = state
    return RedirectResponse('/?sid=' + quote(sid), status_code=303)


@app.get('/search')
def search(q: str = '', sid: str = '', case: str = 'blackfriday', window: str = '24h'):
    """Search every sanitized request in the selected local synthetic dataset."""
    needle = q.strip().casefold()[:80]
    if not needle:
        return {"total": 0, "matches": []}
    rows = current_window(payload(sid, case)['incidents'], window)
    status_query = len(needle) == 3 and needle.isdecimal() and 100 <= int(needle) <= 599
    total = 0
    matches = []
    for row in rows:
        hit = (row['status'] == int(needle)) if status_query else (
            needle in row.get('request_id', '').casefold()
            or needle in row.get('endpoint', '').casefold())
        if hit:
            total += 1
            if len(matches) < 12:
                matches.append({"id":row['request_id'], "status":row['status'],
                                "endpoint":row.get('endpoint','')})
    return {"total":total, "matches":matches}


@app.get('/report')
def download(kind: str='pdf', sid: str='', window: str='24h', case: str = 'blackfriday'):
    state = payload(sid, case)
    rows = current_window(state['incidents'],window)
    text = report_text(rows,state.get('invalid_rows',[]),state.get('redacted_fields',0),state.get('filename','synthetic.csv'))
    if state.get('case') == 'blackfriday':
        text = ("NORTHSTAR ELECTRONICS — BLACK FRIDAY 2026 (FICTIONAL SIMULATION)\n"
                "No real Best Buy or OpenAI customer incident is represented.\n\n" + text)
    base = {'Content-Disposition': f'attachment; filename="api_incident_report.{kind}"',
            'X-Content-Type-Options':'nosniff'}
    if kind == 'pdf':
        stream = io.BytesIO()
        report = SimpleDocTemplate(stream, pagesize=letter, rightMargin=44, leftMargin=44, topMargin=48, bottomMargin=48)
        styles = getSampleStyleSheet()
        styles.add(ParagraphStyle(name='BFTitle', parent=styles['Title'], fontName='Helvetica-Bold', fontSize=19,
                                  leading=23, textColor=colors.HexColor('#14130F'), spaceAfter=12))
        styles.add(ParagraphStyle(name='BFSection', parent=styles['Heading2'], fontName='Helvetica-Bold', fontSize=10,
                                  leading=13, textColor=colors.HexColor('#3B2FE0'), spaceBefore=12, spaceAfter=5))
        styles.add(ParagraphStyle(name='BFBody', parent=styles['Normal'], fontName='Helvetica', fontSize=8.4,
                                  leading=12, spaceAfter=2, wordWrap='CJK'))
        styles.add(ParagraphStyle(name='BFNotice', parent=styles['Normal'], fontName='Helvetica', fontSize=8,
                                  leading=11, textColor=colors.HexColor('#C2410C'), spaceAfter=7))
        parts = [Paragraph('API Incident Investigation Report',styles['BFTitle'])]
        if state.get('case') == 'blackfriday':
            parts.append(Paragraph('NORTHSTAR ELECTRONICS | BLACK FRIDAY 2026 | FICTIONAL SIMULATION',styles['BFNotice']))
        for line in text.splitlines():
            if not line or line == 'API INCIDENT INVESTIGATION REPORT' or set(line)=={'='}:
                if not line: parts.append(Spacer(1,3))
                continue
            if line.startswith('NORTHSTAR ELECTRONICS') or line.startswith('No real Best Buy or OpenAI'):
                continue
            if line.isupper() and len(line) < 110 and (':' not in line or line.startswith('RATE-LIMIT SPIKE CHECK')):
                parts.append(Paragraph(escape(line), styles['BFSection']))
            else:
                parts.append(Paragraph(escape(line), styles['BFBody']))
        report.build(parts)
        return Response(stream.getvalue(),media_type='application/pdf',headers=base)
    if kind == 'md':
        out = '# API Incident Investigation Report\n\n```text\n' + text.replace('```','` ` `') + '\n```\n'
        return Response(out,media_type='text/markdown; charset=utf-8',headers=base)
    if kind == 'json':
        stats=aggregate(rows)
        evidence = {'source': state.get('filename'), 'synthetic_demo':True, 'scenario':state.get('case','upload'), 'accepted_requests':stats['total'],
                    'failed_requests':stats['failed'], 'rate':round(stats['rate'],2),
                    'affected_shopper_sessions':stats.get('affected_sessions'),
                    'observed_later_success_sessions':stats.get('observed_recoveries'),
                    'sessions_with_no_later_success_observed':stats.get('no_later_success'),
                    'status_counts':dict(stats['status_counts']), 'spike_threshold_per_minute':stats['spike_threshold'],
                    'invalid_rows':state.get('invalid_rows',[]), 'sanitized_fields':state.get('redacted_fields',0),
                    'spikes': [{'minute':minute,'count':count,'request_ids':spike_ids(rows,minute)} for minute,count in stats['spikes'].items()],
                    'retry_sequences':stats['retries'],
                    'findings':[{'status':status,'error_code':code,'count':count,'next_step':investigate(status,code)} for (status,code),count in stats['findings'].most_common()],
                    'limitations':['Fictional retailer; synthetic data only','Distinct session IDs do not prove distinct people','No later success observed does not prove an unresolved incident','Unconfirmed root causes', 'Limited secret redaction', 'Retry analysis requires complete operation metadata']}
        return Response(json.dumps(evidence,indent=2),media_type='application/json',headers=base)
    raise HTTPException(status_code=400,detail='Unsupported report format')
