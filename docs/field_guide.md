# DOMINO user and engineering guide

## First session

Start with the [static tour](https://kshitijoh.github.io/domino-demo/) to explore reviewed synthetic results without a login. Its controls select existing observations. For new decisions follow the [installation instructions](../README.md#quick-start) and open the local laboratory.

1. Select **Initialize Simulation → Create a guided decision**. Describe the action and write a measurable objective. Manual entry works without provider access.
2. Give each input a unit and source. Use 0.15 for 15%. A price per item and an item count multiply to currency. Keep missing amounts unresolved. Record uncertainty about demand as a question.
3. Define the success metric and comparison. Choose a calculated result if the metric needs a formula. Give adjustable policy variables and external uncertainties separate roles and explicit ranges. Leave constants fixed.
4. Review and create the pending workspace. In the local Studio, use the advanced editor for structured model specifications or explicitly request discovery and prepare a revision. For a fully configured offline example, import [inventory](../examples/inventory_lab.json). The private staging builder additionally supports manual calculation steps.
5. In **Model Review**, inspect the exact plan, baseline, requirements, models, bounds and assumptions. Review search and mutation separately. Do not approve a guessed relationship to get past a blocked test. AI suggestions require human verification.
6. Run **Decision Tests**. A positive margin is slack for a minimum target. Inspect the actual operator for equality or strict comparisons. Resolve invalid inputs and missing information before comparing policies.
7. Run the **Command Centre** search. Replay a failure and inspect its neighboring points. Use Risk Landscape and Vulnerability Heatmap for observed samples. Inspect the Butterfly Effect separately for qualitative hypotheses.
8. Compare authorized alternatives in Mutation Simulator and Battle Arena. Look for regressions and implementation costs. In Time Machine inspect saved records, approvals and branches. Export Markdown or JSON. Keep reports private. Selection requires a separate review.

## Engineering rationale

| Component | Why it is used |
|---|---|
| Python and Pydantic | Validate explicit units, identifiers and evidence at ingestion and revalidate at trust boundaries. |
| Restricted expressions and Decimal | Evaluate a small set of arithmetic operators without executing generated source. Shared provider expressions must fit the expanded 127-node and 16-level limits. |
| Gemini SDK | Optional proposal generation with bounded requests, schema validation and sanitized errors. Structural acceptance does not verify business meaning. |
| Streamlit and Plotly | Reuse the Python engines for interactive review. Scatter plots and observed brackets avoid inventing a response surface. |
| SQLite | Local transactions preserve exact payloads, immutable versions, signed-off scopes and revocations. Local reviewer labels are unauthenticated. |

The search uses a bounded grid of feasible values, skips duplicates, checks isolated changes and refines observed pass/fail brackets. A compound witness requires a baseline pass and passing isolated changes. The mutation engine varies authorized controls and reuses identical stress assignments. A repair changes a failing assignment to passing. A regression does the reverse. Missing costs remain unknown. Search rankings apply only to the observed alternatives.

## Security and deployment

Serve only the allowlisted [static package](public_demo.md) publicly. Keep the Streamlit laboratory bound to localhost. Local SQLite files are unencrypted. Workspace reports can contain sensitive text. Keep secrets, databases, account data and runtime output outside published files.

The private staging experiment uses a separate managed identity service, restricted data access, signed workspace snapshots and an independent, operator-controlled recovery lock. Authentication alone does not prove tenant isolation. Public access remains blocked pending live policy, quota, expiry and recovery evidence and a durable authority across workers and restarts. The local operator procedure depends on a stable filesystem. Do not enable hosted AI, uploads or public registration on that basis.

## Interview summary

DOMINO tests how a proposed decision can fail and compares policy alternatives on the same evidence. In a hypothetical delivery experiment, 18 compound interactions occurred among 384 evaluated assignments. Reducing the subsidy to 50% repaired 157 failures and left 114. The comparison held order volume fixed across policies. It cannot predict customer response. At equal effort, one-variable sensitivity found more failures in the inventory case. That contrast motivates using both strategies. See the [measured comparisons](evaluation.md) and [architecture](architecture.md).
