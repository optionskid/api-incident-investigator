"""Reproducible fictional NorthStar Electronics Black Friday API log simulation.

No real retailer/customer data or OpenAI traffic is used. Session IDs are synthetic.
"""
from __future__ import annotations

import csv
import gzip
import random
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

SEED = 20261127
TOTAL = 180_000
FAILURES = 32_400
RATELIMITS = 28_000
UNAVAILABLE = 4_400
SESSIONS = 24_000
AFFECTED = 10_240
RECOVERED = 6_880
START = datetime(2026, 11, 27, 9, 0, 0)
HEADERS = ["timestamp", "request_id", "status", "error_code", "endpoint", "latency_ms", "session_id", "operation_id", "attempt"]
ENDPOINTS = ["/v1/responses", "/v1/responses", "/v1/responses", "/v1/embeddings", "/v1/chat/completions", "/v1/audio/transcriptions"]


def allocate(total: int, weights: list[float]) -> list[int]:
    denominator = sum(weights)
    exact = [total * w / denominator for w in weights]
    counts = [int(x) for x in exact]
    remain = total - sum(counts)
    order = sorted(range(len(weights)), key=lambda i: (exact[i] - counts[i], -i), reverse=True)
    for i in order[:remain]:
        counts[i] += 1
    assert sum(counts) == total
    return counts


def create_rows() -> list[tuple]:
    rng = random.Random(SEED)
    windows = 90
    def failure_weight(minute):
        if 11 <= minute <= 26: return 4.0
        if 38 <= minute <= 54: return 3.2
        return 0.07
    r429_minutes = allocate(RATELIMITS, [failure_weight(m) for m in range(windows)])
    r503_minutes = allocate(UNAVAILABLE, [2.0 if 11 <= m <= 26 else 1.4 if 38 <= m <= 54 else 0.08 for m in range(windows)])
    successes = TOTAL - FAILURES
    # Reserve 6,880 successes after the last failure of their affected session.
    recovery_minutes = allocate(RECOVERED, [1]*15)
    ordinary_successes = successes - RECOVERED
    succ_minutes = allocate(ordinary_successes, [2.4 if 11 <= m <= 26 else 1.9 if 38 <= m <= 54 else 1.0 for m in range(windows)])

    affected_sessions = [f"shop_{i:05d}" for i in range(1, AFFECTED + 1)]
    clean_sessions = [f"shop_{i:05d}" for i in range(AFFECTED+1, SESSIONS + 1)]
    assert len(clean_sessions) == 13760
    failure_sessions = affected_sessions[:] + [affected_sessions[rng.randrange(AFFECTED)] for _ in range(FAILURES-AFFECTED)]
    rng.shuffle(failure_sessions)
    clean_success_sessions = clean_sessions[:] + [clean_sessions[rng.randrange(len(clean_sessions))] for _ in range(ordinary_successes-len(clean_sessions))]
    rng.shuffle(clean_success_sessions)
    recovery_ids = affected_sessions[:RECOVERED]
    rng.shuffle(recovery_ids)

    # Explicit same-operation four-attempt sequences, so the retry detector has verifiable evidence.
    # All special entries are HTTP 429 within the two simulated high-traffic windows.
    retry_ops = []
    for i in range(12):
        minute = (13 + i//2) if i < 6 else (41 + (i-6)//2)
        base_second = 8 if i % 2 == 0 else 32
        for attempt in range(1,5):
            retry_ops.append((minute, base_second + (attempt-1)*0.5, f"bf_operation_{i+1:02d}", attempt))
    reserved = Counter(m for m, *_ in retry_ops)
    assert all(r429_minutes[m] >= count for m,count in reserved.items())
    for m,count in reserved.items(): r429_minutes[m] -= count

    events=[]
    def append_event(minute, second, status, session_id, op="", attempt=""):
        timestamp = START + timedelta(minutes=minute,seconds=second)
        endpoint = rng.choice(ENDPOINTS)
        latency_ms = rng.randint(300, 1200) if status == 200 else rng.randint(400,2100) if status == 429 else rng.randint(1400,9500)
        code = "" if status == 200 else "rate_limit_exceeded" if status == 429 else "service_unavailable"
        events.append((timestamp, status, code, endpoint, latency_ms, session_id, op, attempt))

    failed_session_pointer=0
    for minute in range(windows):
        for status,count in ((429,r429_minutes[minute]),(503,r503_minutes[minute])):
            for _ in range(count):
                sid=failure_sessions[failed_session_pointer]; failed_session_pointer+=1
                append_event(minute,rng.uniform(0,59.98),status,sid)
        for _ in range(succ_minutes[minute]):
            append_event(minute,rng.uniform(0,59.98),200,clean_success_sessions.pop())
    for m,sec,operation,attempt in retry_ops:
        sid=failure_sessions[failed_session_pointer]; failed_session_pointer+=1
        append_event(m,sec,429,sid,operation,attempt)
    assert failed_session_pointer == FAILURES
    assert not clean_success_sessions

    # Post-incident recovery observations: at least one later successful API call for these sessions.
    recovery_cursor=0
    for minute,count in enumerate(recovery_minutes, start=95):
        for _ in range(count):
            append_event(minute,rng.uniform(0,59.98),200,recovery_ids[recovery_cursor]);recovery_cursor+=1
    assert recovery_cursor==RECOVERED
    events.sort(key=lambda x:x[0])
    rows=[]
    for idx,event in enumerate(events, start=1):
        dt,status,code,endpoint,latency,sid,operation,attempt = event
        # No offset supplied: timestamps are synthetic retailer-local time, not UTC.
        rows.append((dt.isoformat(timespec='milliseconds'),f"bf_{idx:07d}",status,code,endpoint,latency,sid,operation,attempt))
    assert len(rows)==TOTAL
    assert sum(r[2]>=400 for r in rows)==FAILURES
    assert sum(r[2]==429 for r in rows)==RATELIMITS
    assert sum(r[2]==503 for r in rows)==UNAVAILABLE
    assert len({r[6] for r in rows if r[2]>=400})==AFFECTED
    return rows


def generate(out: Path) -> dict:
    rows=create_rows()
    out.parent.mkdir(parents=True,exist_ok=True)
    with gzip.open(out,"wt",encoding="utf-8",newline="",compresslevel=7) as f:
        writer=csv.writer(f)
        writer.writerow(HEADERS)
        writer.writerows(rows)
    return {"path":str(out),"rows":len(rows),"failed":sum(r[2]>=400 for r in rows),"affected_sessions":len({r[6] for r in rows if r[2]>=400}),"bytes":out.stat().st_size}


if __name__=='__main__':
    print(generate(Path(__file__).with_name('northstar_black_friday_2026.csv.gz')))
