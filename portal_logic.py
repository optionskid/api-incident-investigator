"""Safe-ish, deterministic analysis for a synthetic-only API incident portfolio demo.

This is NOT a production-grade secret scanner. Never upload real customer logs.
"""
from __future__ import annotations

import csv
import gzip
import io
import re
from collections import Counter, defaultdict
from statistics import median
from datetime import datetime, timezone
from typing import Any

from investigation_core import investigate, detect_rate_limit_spikes, detect_retry_storms

REQUIRED_COLUMNS = {"timestamp", "request_id", "status", "error_code"}
SENSITIVE_COLUMN_FRAGMENTS = ("authorization", "api_key", "apikey", "secret", "password", "cookie", "access_token", "refresh_token")
REDACTION_PATTERNS = [
    re.compile(r"(?i)\b(Bearer\s+)\S+"),
    re.compile(r"(?i)\b(x-api-key\s*[:=]\s*)[^\s,;\"']+"),
    re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_-]{8,}\b"),
]


def normalized_timestamp(value: str) -> datetime:
    """Parse ISO timestamps; convert aware timestamps to naive UTC for comparisons."""
    stamp = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    if stamp.tzinfo is not None:
        stamp = stamp.astimezone(timezone.utc).replace(tzinfo=None)
    return stamp


def scrub(value: str, column: str = "") -> tuple[str, bool]:
    """Mask a few well-known patterns; returns sanitized text and changed flag."""
    if any(fragment in column.casefold() for fragment in SENSITIVE_COLUMN_FRAGMENTS):
        return ("[REDACTED]" if value else ""), bool(value)
    result = value
    for pattern in REDACTION_PATTERNS:
        result = pattern.sub(lambda m: (m.group(1) + "[REDACTED]") if m.lastindex else "[REDACTED]", result)
    return result, result != value


def read_csv(data: bytes | str) -> dict[str, Any]:
    """Parse upload into sanitized rows. Invalid records are skipped with counts.

    No raw uploaded bytes are written to disk by this function.
    """
    if isinstance(data, bytes):
        if data[:2] == b"\x1f\x8b":
            try:
                data = gzip.decompress(data)
            except (OSError, EOFError) as exc:
                raise ValueError("Invalid compressed CSV file") from exc
            if len(data) > 40 * 1024 * 1024:
                raise ValueError("Decompressed CSV exceeds the 40MB demo limit")
        text = data.decode("utf-8-sig")
    else:
        text = data.lstrip("\ufeff")
    reader = csv.DictReader(io.StringIO(text, newline=""))
    if not reader.fieldnames:
        raise ValueError("The CSV is empty or has no header row.")
    columns = {str(h).strip() for h in reader.fieldnames if h is not None}
    missing = REQUIRED_COLUMNS - columns
    if missing:
        raise ValueError("Missing required CSV columns: " + ", ".join(sorted(missing)))
    records, invalid_rows, redacted_fields = [], [], 0
    for line_number, source in enumerate(reader, start=2):
        if None in source or not isinstance(source, dict):
            invalid_rows.append(line_number)
            continue
        try:
            row = {str(k).strip(): (v or "").strip() for k, v in source.items()}
            status = int(row["status"])
            if not 100 <= status <= 599:
                raise ValueError("Invalid HTTP status")
            if not row["request_id"]:
                raise ValueError("Missing request_id")
            normalized_timestamp(row["timestamp"])
        except (ValueError, TypeError, KeyError, OverflowError):
            invalid_rows.append(line_number)
            continue
        safe_row = {}
        for k, v in row.items():
            safe_row[k], changed = scrub(v, k)
            redacted_fields += int(changed)
        safe_row["status"] = status
        records.append(safe_row)
    return {"incidents": records, "invalid_rows": invalid_rows, "redacted_fields": redacted_fields}


def aggregate(incidents: list[dict]) -> dict[str, Any]:
    status_counts = Counter(x["status"] for x in incidents)
    failed = sum(1 for x in incidents if x["status"] >= 400)
    findings = Counter((x["status"], x.get("error_code", "")) for x in incidents if x["status"] >= 400)
    # High-volume operations require a baseline-calibrated threshold rather than
    # four HTTP 429s/minute. Preserve the 4/minute threshold for small test files.
    minute_429 = Counter(x['timestamp'][:16] for x in incidents
                         if x['status'] == 429 and x.get('error_code') == 'rate_limit_exceeded')
    threshold = 4 if len(incidents) < 500 else max(4, int(median(minute_429.values()) * 6)) if minute_429 else 4
    spikes = detect_rate_limit_spikes(incidents, threshold=threshold)
    retries = detect_retry_storms(incidents)
    complete_retry_metadata = bool(incidents) and all(
        x.get("operation_id")
        and str(x.get("attempt", "")).isdigit()
        and int(x["attempt"]) >= 1
        for x in incidents
    )
    latencies = []
    for row in incidents:
        try:
            val = float(row.get("latency_ms", ""))
            if 0 <= val <= 3_600_000:
                latencies.append(val)
        except (ValueError, TypeError):
            continue
    latencies.sort()
    p95 = latencies[max(0, -(-95 * len(latencies) // 100) - 1)] if latencies else None
    # Shopper impact counts distinct pseudonymous session IDs, NOT API attempts.
    # A session has an observed recovery only if a successful request follows
    # its last failed request. No later success is not proof of ongoing failure.
    last_fail = {}
    last_success = {}
    sessions_present = 0
    for row in incidents:
        sid = row.get('session_id', '')
        if not sid:
            continue
        sessions_present += 1
        timestamp = row['timestamp']
        if row['status'] >= 400:
            if timestamp > last_fail.get(sid, ''):
                last_fail[sid] = timestamp
        elif 200 <= row['status'] < 300:
            if timestamp > last_success.get(sid, ''):
                last_success[sid] = timestamp
    recovered = sum(last_success.get(sid, '') > date for sid, date in last_fail.items())
    affected = len(last_fail)
    # Store only derived values / sanitized metadata in results.
    return {"total": len(incidents), "failed": failed,
            "affected_sessions": affected if sessions_present else None,
            "observed_recoveries": recovered if sessions_present else None,
            "no_later_success": affected - recovered if sessions_present else None,
            "session_coverage": sessions_present,
            "spike_threshold": threshold,
            "rate": (failed / len(incidents) * 100) if incidents else 0.0,
            "status_counts": status_counts, "findings": findings,
            "spikes": spikes, "retries": retries,
            "retry_metadata_complete": complete_retry_metadata,
            "p95_latency_ms": p95,
            "latency_coverage": len(latencies)}


def request_ids_for(incidents: list[dict], status: int, error_code: str) -> list[str]:
    return [x["request_id"] for x in incidents if x["status"] == status and x.get("error_code", "") == error_code]


def spike_ids(incidents: list[dict], minute: str) -> list[str]:
    return [x["request_id"] for x in incidents
            if x["status"] == 429 and x.get("error_code") == "rate_limit_exceeded"
            and x["timestamp"][:16] == minute]


def report_text(incidents: list[dict], invalid_rows: list[int], redacted_fields: int,
                source: str = "Synthetic demonstration CSV") -> str:
    s = aggregate(incidents)
    lines = ["API INCIDENT INVESTIGATION REPORT", "=" * 34, f"Source: {source}",
             "Demo only. Results are preliminary, not a root-cause determination.", "",
             f"Accepted requests: {s['total']}", f"Failed requests: {s['failed']}",
             f"Error rate: {s['rate']:.1f}%", f"Invalid rows skipped: {len(invalid_rows)}",
             f"Text fields sanitized: {redacted_fields}", "",
             "HTTP STATUS BREAKDOWN"]
    for status, count in sorted(s["status_counts"].items()):
        lines.append(f"HTTP {status}: {count:,}")
    if s['affected_sessions'] is not None:
        lines += ["", "CUSTOMER IMPACT (PSEUDONYMOUS SESSION IDS)",
                  f"Distinct sessions with failed calls: {s['affected_sessions']:,}",
                  f"Sessions with a later successful response: {s['observed_recoveries']:,}",
                  f"Sessions with no later successful response observed: {s['no_later_success']:,}",
                  "These are synthetic sessions, not verified unique people or orders."]
    lines += ["", f"RATE-LIMIT SPIKE CHECK (DEMO THRESHOLD: {s['spike_threshold']} PER MINUTE)"]
    if s["spikes"]:
        lines.append(f"Qualifying rate-limit minutes: {len(s['spikes']):,}")
        clusters = []
        for minute, count in sorted(s['spikes'].items()):
            stamp = normalized_timestamp(minute)
            if clusters and (stamp - clusters[-1][-1][0]).total_seconds() == 60:
                clusters[-1].append((stamp, count, minute))
            else:
                clusters.append([(stamp, count, minute)])
        for group in sorted(clusters, key=lambda events: -sum(e[1] for e in events))[:5]:
            first, last = group[0], group[-1]
            start_text = first[0].strftime('%Y-%m-%d %H:%M')
            end_text = last[0].strftime('%H:%M')
            sample_ids = spike_ids(incidents, first[2])[:8]
            lines.append(f"Elevated 429 window: {start_text} to {end_text}; "
                         f"{sum(x[1] for x in group):,} matching responses; "
                         f"peak {max(x[1] for x in group):,} per minute")
            lines.append("Sample request IDs: " + ", ".join(sample_ids)
                         + "; complete evidence in source synthetic CSV")
    else:
        lines.append("No qualifying spike detected in provided records.")
    lines += ["", "RETRY SEQUENCE CHECK"]
    if s["retries"]:
        lines.append(f"Qualifying retry operations: {len(s['retries']):,}")
        for operation_id, detail in list(s["retries"].items())[:12]:
            lines.append(f"Operation {operation_id}: {detail['retry_count']} rapid retries")
            lines.append("Request IDs: " + ", ".join(detail["request_ids"][:12]))
    else:
        lines.append("No qualifying retry sequence detected in provided records.")
    if not s["retry_metadata_complete"]:
        lines.append("LIMITATION: Some records lack usable retry metadata; absence of an alert does not mean no retries occurred.")
    lines += ["", "INVESTIGATION FINDINGS"]
    if not s["findings"]:
        lines.append("No HTTP failures found in accepted records.")
    for (status, code), count in s["findings"].most_common():
        ids = request_ids_for(incidents, status, code)
        lines += [f"HTTP {status} | {code or 'unspecified'} | {count:,} occurrence(s)",
                  "Sample request IDs: " + ", ".join(ids[:12])
                  + (f" (+{len(ids)-12:,} additional IDs in source CSV)" if len(ids)>12 else ""),
                  "Next step: " + investigate(status, code), ""]
    lines += ["", "DATA QUALITY & LIMITATIONS",
              f"Rows rejected during validation: {len(invalid_rows)}",
              "Credential redaction recognizes limited patterns; do not upload real customer data.",
              "A high count of errors does not, by itself, establish the cause."]
    return "\n".join(lines)


def chart_data(incidents: list[dict]) -> dict[str, Any]:
    """Construct display statistics based only on available sanitized records."""
    if not incidents:
        return {"traffic": [], "failure_breakdown": [], "heatmap": None, "timelines": []}
    timestamps = [normalized_timestamp(r["timestamp"]) for r in incidents]
    min_dt, max_dt = min(timestamps), max(timestamps)
    by_minute = (max_dt - min_dt).total_seconds() <= 3600
    traffic = defaultdict(lambda: {"total": 0, "failed": 0})
    for r in incidents:
        dt = normalized_timestamp(r["timestamp"])
        bucket = dt.strftime("%Y-%m-%d %H:%M") if by_minute else dt.strftime("%Y-%m-%d %H:00")
        traffic[bucket]["total"] += 1
        traffic[bucket]["failed"] += int(r["status"] >= 400)
    traffic_data = [{"period": k, **v} for k, v in sorted(traffic.items())]
    failures = Counter()
    for r in incidents:
        code = r["status"]
        if code == 429: key = "429 Rate limited / quota"
        elif code == 401: key = "401 Unauthorized"
        elif code >= 500: key = "5xx Server errors"
        elif code >= 400: key = "Other 4xx"
        else: continue
        failures[key] += 1
    # Heatmap exists only if real endpoint values are present in this CSV.
    endpoint_rows = [r for r in incidents if r.get("endpoint")]
    heatmap = None
    if endpoint_rows:
        # A two-hour enterprise case must keep minute-level fidelity in its
        # heatmap; hourly grouping hid both synthetic Black Friday waves.
        fmt = "%Y-%m-%d %H:%M" if (max_dt - min_dt).total_seconds() <= 86400 else "%Y-%m-%d %H:00"
        buckets = sorted({normalized_timestamp(r["timestamp"]).strftime(fmt) for r in endpoint_rows})
        endpoints = [x for x,_ in Counter(r["endpoint"] for r in endpoint_rows).most_common(7)]
        grouped = Counter((r["endpoint"], normalized_timestamp(r["timestamp"]).strftime(fmt))
                          for r in endpoint_rows if r["status"] == 429 and r.get("error_code") == "rate_limit_exceeded")
        heatmap = {"x": buckets, "y": endpoints,
                   "z": [[grouped[(ep, bucket)] for bucket in buckets] for ep in endpoints]}
    ops = defaultdict(list)
    for r in incidents:
        if r.get("operation_id") and str(r.get("attempt", "")).isdigit():
            ops[r["operation_id"]].append(r)
    timelines = []
    for op, rows in ops.items():
        rows.sort(key=lambda x: normalized_timestamp(x["timestamp"]))
        base = normalized_timestamp(rows[0]["timestamp"])
        if len(rows) >= 2:
            for r in rows:
                timelines.append({"operation_id": op, "request_id": r["request_id"],
                                  "seconds": (normalized_timestamp(r["timestamp"]) - base).total_seconds(),
                                  "attempt": int(r["attempt"]), "status": r["status"]})
    return {"traffic": traffic_data, "failure_breakdown": [{"name":k,"count":v} for k,v in failures.items()],
            "heatmap": heatmap, "timelines": timelines}
