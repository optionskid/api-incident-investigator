from investigation_core import investigate, detect_rate_limit_spikes
from investigation_core import detect_retry_storms

def test_authentication():
    assert investigate(401, "invalid_api_key") == \
        "Check API authentication"


def test_permissions():
    assert investigate(403, "permission_denied") == \
        "Check permissions and access restrictions"


def test_rate_limit():
    assert investigate(429, "rate_limit_exceeded") == \
        "Check rate limits and retry behavior"


def test_quota():
    assert investigate(429, "insufficient_quota") == \
        "Check API credits and billing limits"


def test_server_error():
    assert investigate(500, "server_error") == \
        "Investigate possible server problems"

def test_rate_limit_spike():

    logs = [
        {
            "timestamp": "2026-11-19T09:01:05",
            "status": 429,
            "error_code": "rate_limit_exceeded"
        }
        for _ in range(4)
    ]

    # Quota errors should not count as rate-limit spikes
    logs.append({
        "timestamp": "2026-11-19T09:01:45",
        "status": 429,
        "error_code": "insufficient_quota"
    })

    result = detect_rate_limit_spikes(logs)

    assert result == {"2026-11-19T09:01": 4}

def test_retry_storm_detection():
    logs = [
        {
            "operation_id": "op_100",
            "request_id": f"req_{attempt}",
            "attempt": attempt,
            "timestamp": f"2026-11-20T09:00:{(attempt - 1) * 5:02d}",
            "status": 429,
            "error_code": "rate_limit_exceeded"
        }
        for attempt in range(1, 5)
    ]

    result = detect_retry_storms(logs)

    assert result["op_100"]["retry_count"] == 3
    assert len(result["op_100"]["request_ids"]) == 4

def test_error_spike_is_not_automatically_retry_storm():
    logs = [
        {
            "timestamp": "2026-11-20T09:00:05",
            "request_id": f"req_{i}",
            "status": 429,
            "error_code": "rate_limit_exceeded"
        }
        for i in range(4)
    ]

    # Four rate-limit errors should trigger a spike
    spikes = detect_rate_limit_spikes(logs)

    assert spikes == {"2026-11-20T09:00": 4}

    # But without operation IDs and attempt numbers,
    # we cannot establish that these were retries
    retries = detect_retry_storms(logs)

    assert retries == {}
