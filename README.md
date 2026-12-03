# API Incident Investigator
### Black Friday Enterprise Case Study

A Python-based investigation tool for analyzing API failures, rate-limit spikes, retry patterns, and customer impact.

## Dashboard Preview

![Black Friday Enterprise Incident Dashboard](Black_Friday_Enterprise_Dashboard_Preview.png)

**Simulated enterprise incident**
- 180,000 API requests analyzed
- 32,400 failed API requests
- 10,240 affected shopper sessions
- 28,000 HTTP 429 rate-limit errors
- 4,400 HTTP 503 service-unavailable errors

[View Sample Incident Report (PDF)](Black_Friday_Sample_Incident_Report.pdf)

## About This Project

A fully synthetic portfolio demonstration featuring NorthStar Electronics, a fictional large electronics retailer experiencing AI shopping assistant failures during Black Friday, November 27, 2026.

This is not a real OpenAI or retailer incident. No actual customer information is used.

The project was developed using Python and AI-assisted coding, with automated tests to validate the investigation logic.

The visual interface uses a reusable HTML design template. All counts, trends, retry analysis, distinct-session impact, and reports are calculated from synthetic CSV records using Python.

**Development note:** This is a personal learning and portfolio project, developed with AI-assisted coding and verified with automated tests. The simulation is not affiliated with or endorsed by any AI provider or retailer.

## Run Locally (Windows)

1. Download the project using **Code → Download ZIP** on this GitHub page, then extract the ZIP to a folder on your computer.
2. Double-click **`run_portal.bat`**. Alternatively open the folder in VS Code and run:

   ```powershell
   python -m pip install -r requirements.txt
   python dashboard.py
   ```

3. Open **http://127.0.0.1:8502** in your browser. Stop with **Ctrl+C** in the terminal.

**Do not** use `streamlit run` for this edition; it uses a local FastAPI server for closer fidelity to the original HTML.

## Fictional NorthStar Electronics case

The portal opens directly to the **Black Friday case**. Data are derived from `northstar_black_friday_2026.csv.gz`, a compressed synthetic file that contains 180,000 individual API attempts.

| Synthetic metric | Value | Method |
|---|---:|---|
| API requests | 180,000 | Individual CSV rows |
| Failed API requests | 32,400 (18.0%) | HTTP status >= 400 |
| Rate-limited requests | 28,000 | HTTP 429 |
| Service-unavailable requests | 4,400 | HTTP 503 |
| Affected shopper sessions | 10,240 | Distinct synthetic `session_id` values with >=1 failure |
| Sessions with later success | 6,880 | A successful API attempt after that session's last failure |
| No later success observed | 3,360 | **Not proof the customer was still impacted** |

It includes two distinct elevated failure windows, **09:11–09:26** and **09:38–09:54**, plus 12 modeled operation chains that each have three retries. These retry chains are evidence of repeated attempts **in the simulation**, not proof they caused the larger incident.

The dashboard uses a contextual demonstration alert threshold for high-volume data (six times the median observed HTTP 429-per-minute count, minimum four) instead of the small-file four-per-minute trigger.

### Customer escalation story

> Our shopping assistant is returning errors while customers compare Black Friday deals. We estimate more than 10,000 shopper sessions are affected. Please help us identify what is happening and what we should investigate next.
>
> — **Simulated** NorthStar Electronics support ticket

What an investigator can establish from these records: the request and error counts, a rise in failures during two windows, the affected synthetic session count, and observed retry patterns. They **cannot** establish a definitive root cause, a company-wide outage, a confirmed number of individual people, or business revenue losses from these logs alone.

## Change scenarios or upload test data

Use the scenario toggle at the top:

- **Black Friday case** — the 180,000-request synthetic enterprise simulation, default on startup.
- **Technical demo** — the earlier 112-request showcase.
- **Upload new logs** — upload synthetic `.csv` or `.csv.gz` files under **5 MB compressed/file size**. The compressed Black Friday source is included if you want to demonstrate upload and recalculation.

Other included files:

- `retry_test_logs.csv`: 4 API attempts belonging to one logical operation, 3 retries.
- `demo_api_logs.csv`: small baseline technical test data.
- `bad_test_upload.csv`: demonstrates invalid-row handling.

Required columns: `timestamp,request_id,status,error_code`.
Optional columns: `endpoint,latency_ms,session_id,operation_id,attempt`.

## Functional features

- Four calculated KPIs, sparklines, and timestamp-aware traffic/failure chart.
- HTTP status donut and endpoint/minute heatmap.
- Grouped rate-limit spike windows with an adjustable contextual threshold.
- Retry timelines, rapid-attempt classification, and supporting operation IDs.
- Distinct synthetic affected-session count and later-success observation.
- Search all sanitized API records by request ID, HTTP status, or endpoint.
- Working PDF, Markdown, and JSON incident report downloads.
- Partial secret masking, input validation, and data-quality indicators.

Important: **This is not a production-grade redaction or security tool.** Never upload real banking logs, customer data, secrets, or proprietary information. The local process holds sanitized data in memory; it is not an enterprise hosted service. Search and upload are intentionally provided only for synthetic examples.

## Regenerate the large synthetic dataset

The source is compressed so the project is easier to transfer and stays within the local upload limit. To regenerate the same deterministic dataset:

```powershell
python generate_black_friday.py
```

The generator uses a fixed random seed and produces 180,000 synthetic CSV rows. There are no calls to OpenAI APIs and no billable model usage.


## Automated tests

```powershell
python -m pytest -q
```

The test suite covers HTTP error classification, spike and retry detection, CSV validation, session deduplication, scenario selection, compressed uploads, full-volume search, report downloads, and chart regression tests.

The GitHub-ready version passed **36 automated tests**.


## Files to show a hiring manager

- `CASE_STUDY.md` — short enterprise escalation narrative, evidence, and recommended next steps.
- `Black_Friday_Sample_Incident_Report.pdf` — example output from the simulated case, readable without installing Python.
- `DEMO_SCRIPT.md` — walkthrough demonstrating the full support investigation.
- `reference_original.html` — the HTML/CSS layout template (contains static placeholders that are replaced with calculated data by the Python backend).

The portal URL `127.0.0.1:8502` is available **only on the computer running the app**. An external hiring manager needs a recording, screen-share, or separate deployment. The packaged project itself can be run locally using the steps above.
