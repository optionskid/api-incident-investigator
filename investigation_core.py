from collections import defaultdict
from datetime import datetime
from collections import Counter
def investigate(status, error_code):

    if 200 <= status < 300:
        return "Request successful"

    elif status == 401:
        return "Check API authentication"

    elif status == 403:
        return "Check permissions and access restrictions"

    elif status == 429:
        if error_code == "insufficient_quota":
            return "Check API credits and billing limits"

        return "Check rate limits and retry behavior"

    elif status >= 500:
        return "Investigate possible server problems"

    else:
        return "Further investigation required"

def detect_rate_limit_spikes(incidents, threshold=4):

    counts = Counter()

    for incident in incidents:

        if (
            incident["status"] == 429
            and incident["error_code"] == "rate_limit_exceeded"
        ):
            minute = incident["timestamp"][:16]
            counts[minute] += 1

    spikes = {
        minute: count
        for minute, count in sorted(counts.items())
        if count >= threshold
    }

    return spikes


def detect_retry_storms(incidents, minimum_retries=3, window_seconds=60):
    operations = defaultdict(list)

    for incident in incidents:
        operation_id = incident.get("operation_id")

        if not operation_id:
            continue

        try:
            attempt = int(incident["attempt"])
            timestamp = datetime.fromisoformat(incident["timestamp"])
        except (KeyError, ValueError, TypeError):
            continue

        if attempt < 1:
            continue

        operations[operation_id].append(
            (timestamp, attempt, incident.get("request_id", "unknown"))
        )

    alerts = {}

    for operation_id, events in operations.items():
        events.sort()

        for start, _, _ in events:
            window = [
                event for event in events
                if 0 <= (event[0] - start).total_seconds() <= window_seconds
            ]

            retries = {
                event[1] for event in window if event[1] > 1
            }

            if len(retries) >= minimum_retries:
                alerts[operation_id] = {
                    "retry_count": len(retries),
                    "request_ids": [event[2] for event in window]
                }
                break

    return alerts
