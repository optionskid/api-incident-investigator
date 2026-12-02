# Black Friday Enterprise Incident — Support Engineering Simulation

**FICTIONAL CASE STUDY | NorthStar Electronics | Friday, November 27, 2026**

This case deliberately uses a fictional electronics retailer. The retailer, shoppers, incident, and all logs are synthetic. It is not an incident at Best Buy or OpenAI.

## 1. The customer escalation

> We're seeing intermittent errors in the AI-powered product comparison assistant during our Black Friday promotion. Shoppers report unanswered questions, failures loading recommendations, and delayed responses. We estimate more than 10,000 shopper sessions have encountered at least one failure. Our dashboards are showing HTTP 429 and 503 responses, and leadership needs a clear impact assessment and a plan to investigate.

**What a Support Engineer should do first:** acknowledge business impact, determine onset and scope, request a few representative request IDs and time ranges, check the project/organization configuration and usage telemetry, and examine API errors and any published service-status information. Do not ask customers to share secret API keys.

## 2. Log evidence from the simulation

| Observation | Calculated evidence |
|---|---:|
| API attempts | 180,000 |
| Failed attempts | 32,400 (18.0%) |
| HTTP 429 / `rate_limit_exceeded` | 28,000 |
| HTTP 503 / `service_unavailable` | 4,400 |
| Distinct failed synthetic shopper sessions | 10,240 |
| Affected sessions with a later 2xx response | 6,880 |
| Affected sessions with no later 2xx response observed | 3,360 |
| First elevated 429 window | 09:11–09:26 |
| Second elevated 429 window | 09:38–09:54 |
| Explicit four-attempt operation chains | 12 (3 retries per chain) |

Distinct synthetic session IDs are used so a shopper with six failed API attempts is **not** counted as six affected shoppers. A session with a later successful API request is only an **observed success**; it does not prove the customer completed a purchase or that all subsequent actions succeeded. A session with no later success in the log does not prove a continuing failure.

**Request timestamps are synthetic retailer-local time and have no actual timezone offset.** Do not present them as UTC without a grounded timezone.

## 3. Investigative hypotheses (not confirmed conclusions)

- **Traffic and limits:** request or token demand may exceed the retailer's configured API limits during the promotion. Review error bodies, RPM/TPM usage and project-level limits.
- **Retries:** modeled same-operation attempts include short, repeated retries; check whether client retry behavior amplifies load. The logs do not establish that retries caused the incident.
- **503 responses:** service-unavailable errors need separate examination. Review request IDs, timestamps, response headers, account/region scope, service status, and whether errors correlate with the traffic waves.
- **Customer impact:** synthesize distinct session IDs and later successes rather than reporting raw API failure attempts as people impacted.

## 4. Recommended response plan

1. **Triage:** confirm onset, affected paths, account/project scope, sample request IDs, and error message types. Determine whether the issue is localized to one customer integration or more widespread.
2. **Mitigation:** assess bounded concurrency and backoff with jitter for transient or rate-limit errors, and investigate a fallback shopping experience if appropriate. Check actual rate limits before suggesting increases.
3. **Customer update:** communicate known impact, what evidence is under review, and the next update checkpoint. Avoid declaring a root cause until verified.
4. **Handoff:** share incident counts, grouped spike windows, representative request IDs, explicit retry chains, and the limitations of available metadata with engineering or on-call teams.
5. **Follow-up:** validate recovery against fresh customer metrics, review retry policies, and document preventive improvements.

## 5. Example customer-facing update (simulated)

> Thanks for flagging the disruption during your Black Friday promotion. The logs you provided show elevated HTTP 429 responses alongside some HTTP 503 failures, and the impact appears concentrated in two periods. We're reviewing representative request IDs and the application's request volume and retry behavior to understand the contributing factors. We have not confirmed a root cause. In parallel, it may be helpful to review concurrency controls and bounded retries with exponential backoff and jitter, and consider a temporary fallback for customers who cannot load AI recommendations. We'll use the next set of observations to confirm whether service is stabilizing.

## 6. Demonstration integrity

The Python application actually parses 180,000 generated CSV rows, calculates the numbers above, displays evidence, and exports PDF/Markdown/JSON. The scenario is intentionally designed to exercise a support workflow, not to claim that any retailer or API provider had these real-world issues.
