# Hiring-manager demonstration (fictional Black Friday incident)

This is a synthetic portfolio case study, not an actual OpenAI customer event.

## Short verbal introduction

> I built an API Incident Investigator because I wanted to apply my experience investigating high-impact systems issues to developer support. To test it under realistic conditions, I created a fictional Black Friday escalation at NorthStar Electronics, a large electronics retailer. The app analyzes 180,000 synthetic API attempts, finds failure patterns, deduplicates affected shopper sessions, identifies retry sequences, and produces a structured investigation report. I used Python for the actual analysis rather than showing hardcoded dashboard metrics.

## Suggested screen demonstration

1. **Open the portal** (default Black Friday case). Point to the synthetic warning and customer escalation narrative.
2. **Describe the scope:** 180,000 requests; 32,400 failed attempts; 18.0% failure rate; 28,000 HTTP 429 and 4,400 HTTP 503.
3. **Clarify customer impact:** 10,240 distinct affected *sessions*, versus 32,400 failed attempts. Show the 6,880 sessions with later success and 3,360 with no later success observed. Do not claim 3,360 still failed without additional evidence.
4. **Inspect the traffic and heatmap:** two elevated failure windows (09:11–09:26 and 09:38–09:54). Explain the contextual threshold is calibrated differently from the small four-error test.
5. **Open the retry panel:** the synthetic log contains explicit shared operation IDs and attempt numbers. Explain why a 429 spike alone does not prove a retry storm.
6. **Generate and open the PDF or Markdown report**, which includes evidence and preliminary troubleshooting recommendations.
7. **Search a request:** enter `bf_0180000` (last row) or `429` (status) and show the backend search actually covers the full 180,000-record dataset.
8. **Switch to Technical demo** to show the earlier 112-request case, or upload `retry_test_logs.csv` to show four requests and three retries.

## Engineering decisions to explain

- Count affected synthetic sessions, not failed HTTP attempts, to avoid exaggerating impact.
- Distinguish HTTP 429 rate limits from other errors; treat HTTP 503 separately.
- Treat retry patterns as **observed behavior**, not proven causation.
- Calibrate the rate-limit spike threshold for high-volume traffic.
- Require request IDs and timestamps for evidence-based investigation.
- Preserve privacy: fictional data only, limited redaction, and no API secrets in source files.
- Use automated regression tests and report exports to avoid dashboard/report inconsistencies.

## If asked what you would improve for production

> I'd add stronger streaming ingestion, standardized timestamp/timezone handling, robust secret detection, authenticated access and storage controls, organization-level API telemetry, alert threshold calibration from historical baseline, and end-to-end tests against real API error schemas. This version is deliberately a local synthetic prototype.
