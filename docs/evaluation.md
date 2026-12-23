# DOMINO v1.0 evaluation and release readiness

**Decision — suitable for a supervised local demonstration with hypothetical inputs. Block public interactive deployment.** This study evaluates the Phase 7 implementation at `9df74f62eba8478ca80fcf36c84e938dc419022d`. The later v1.0.0 release covers local use only. This study does not certify a hosted service.

## Portfolio summary

Three hypothetical decisions passed their baseline tests. In a 384-assignment delivery experiment, bounded search found 271 failing assignments including 18 verified interactions. A one-variable sweep found 210 failures at the same evaluation count. Holding environments fixed, a 50% subsidy repaired 157 of the 271 failures while leaving 114. On the inventory fixture the one-variable sweep found **more** failures at equal effort. On workshop staffing the methods agreed. These finite experiments measure failure discovery under selected test designs. They cannot predict business outcomes.

## Reproduction

From the project root with the pinned local Python environment, run the commands below separately. No credentials, network or user workspaces are required. The evaluation creates temporary SQLite directories inside ignored `data/`, uses only the pinned delivery fixture and two digest-checked hypothetical JSON files, and removes its databases on normal completion. Fixture reviews apply only there. The JSON artifacts are replaced on a successful rerun.

```sh
.venv/bin/python -m scripts.evaluate_release
.venv/bin/python -m pytest -q
.venv/bin/python -m pip check
.venv/bin/python -m scripts.verify_decision_tests
.venv/bin/python -m scripts.verify_scenarios
.venv/bin/python -m scripts.verify_adversarial_search
.venv/bin/python -m scripts.verify_mutations
.venv/bin/python -m scripts.verify_functional
.venv/bin/python -m scripts.verify_lab
.venv/bin/python -m scripts.verify_persistence
git diff --check
git status --short -uall
```

[Deterministic results](evaluation.json) include facts, formulas, requirement bindings, search and mutation specifications, counts, witnesses, intervals and every evaluated policy in fixture ranking order. Decimal outputs are strings. Unlisted violation counts are zero. Reproduction points use axis order from `specification.stress.axes`. Local timing samples and allocation peaks are in Git-ignored `data/release_benchmark.json`. The report below preserves this run's measurements.

## Design and controls

- **Baseline** runs the compiled original policy once with no perturbations. Each domain passed all its requirements with zero violations. A single point cannot identify a transition or interaction.
- **One variable at a time (OAT)** uses the same authorized search ledger, numerical engine, constraints, limits and baseline. Visit each axis endpoint, then successively bisect the remaining tick intervals breadth first, rounding midpoint indices down. No result guides the next point. Stop at a resource limit or exhaustion. The harness uses the private Phase 5 ledger interface, so changes to that interface require review.
- **DOMINO search** uses bounded-v1 endpoints and interleaved singles, corners, pairs, grid and seeded random proposals where applicable. It checks isolated components, narrows observed transitions and refines failures within budget. Each candidate goes through the same feasibility and approval gates. Repeated and infeasible proposals consume attempts but do not count as mathematical evaluations.
- **Paired mutation** reruns the original search, checks exact agreement and evaluates alternatives against that same ledger. No additional stress domain was configured. Policies are ranked by failed assignments using the existing deterministic tie-breaks. Results are paired observations without estimates of customer response, causal attribution or global optimality. A repair passes every requirement on a formerly failing assignment. A new failure breaks a previously passing assignment. Remaining failures exclude new failures.
- These are experimental baselines. Existing decision support products can implement sensitivity analysis, simulation, optimization and stress tests. No competing product was benchmarked. The sample is adaptive, correlated and deliberately stress-seeking. No occurrence probabilities, confidence intervals or industry-wide performance claims follow.

### Computational effort and failures

Each count includes the original baseline once per search. All runs had zero invalid and zero incomplete assignments. A failing assignment can violate several tests. The last column counts requirement-specific pass/fail brackets on isolated slices, with adjacent tick pairs in parentheses.

| Domain and method | Attempts | Duplicates | Infeasible | Evaluated / cap | Pass | Fail | Failed tests | Interactions | Brackets |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Delivery OAT |400|0|16|384/384|174|210|271|0|6 (0)|
| Delivery search |556|155|17|384/384|113|271|381|18|5 (5)|
| Inventory OAT |35|0|0|35/96|10|25|25|0|1 (1)|
| Inventory search |272|176|0|96/96|28|68|68|0|1 (1)|
| Workshop OAT |9|0|0|9/9|3|6|6|0|1 (1)|
| Workshop search |27|18|0|9/9|3|6|6|0|1 (1)|

**Matched counts.** Compare the first min(OAT count, search count) unique feasible observations in encounter order. Delivery and workshop use the full rows above. Inventory has only 35 unique single-axis points including baseline. At 35 evaluations OAT found 25 failures and DOMINO found 19. OAT covers every demand level while mixed sampling spends effort on price combinations. At four cartons even the highest allowed price stays inside budget. This is a retrospective prefix comparison, not a separately retuned search. Equal evaluation counts need not imply equal elapsed time, points or overhead. The 61-failure delivery count difference does not identify which exact failures overlap.

## Domain findings

### A · Monthly free delivery

Maintain contribution with 14,000 orders, INR 1,000 average order value (AOV), 0.25 margin and INR 60 carrier cost per order. Control the business subsidy fraction from 0.50 to 1 in 0.05 steps. Original fraction 1. Search AOV 900–1,000 and carrier cost 60–80 in INR 0.01 steps, orders 12,000–18,000 in unit steps and fixed margin 0.25. Require orders × AOV ≤ INR 17 million. Seed 4105, 2,048 attempts allowed, five grid levels and refinement depth 16.

Business unit cost equals carrier cost × subsidy. Contribution equals orders × (AOV × margin − business unit cost). The cap applies to **business-funded** expenditure, orders × business unit cost. Total carrier expenditure is orders × carrier cost. They coincide at full subsidy.

| Requirement | Baseline | OAT failures | Search failures | Worst search violation |
|---|---:|---:|---:|---:|
| Contribution ≥ INR 2,500,000 |2,660,000|178|183|INR 760,000|
| Business expenditure ≤ INR 1,000,000 |840,000|61|109|INR 440,000|
| Orders ≤ 15,000 |14,000|32|89|3,000 orders|

**Local pass → fail.** AOV 954.29 → 954.28 for contribution. Carrier cost 71.42 → 71.43 for both contribution and spending. Orders 13,158 → 13,157 for contribution and 15,000 → 15,001 for capacity. OAT also bracketed the expenditure limit at 16,625 → 16,687 orders, beyond the capacity ceiling. The mixed search missed that separate bracket. Intervals concern individual tests with other inputs fixed. They are not universal thresholds.

**Interaction witness.** AOV 989.96 alone gives INR 2,624,860 contribution. Moving orders alone to 13,334 gives INR 2,533,460. Each passes all three tests. Together they yield INR 2,499,991.66, short by INR 8.34. All 18 interactions required a passing baseline, passing isolated assignments and a failing combination. OAT cannot visit those combinations. This demonstrates a joint numerical failure, not proof of behavioral causation.

Six alternatives were evaluated in 2,688/2,688 paired evaluations. Fractions 0.50, 0.55, 0.60, 0.70, 0.90 and 0.95 repaired 157, 149, 139, 123, 67 and 51 failures respectively, with zero newly failing assignments. At 0.50 the remaining 114 include capacity pressure. Worst shortfall fell to INR 280,000 and expenditure excess to zero. Capacity excess remained 3,000 orders. Customers pay the residual in this hypothetical model. Demand response, implementation cost and operational feasibility are unknown.

### B · Weekly retail replenishment

Cover demand within budget. Purchase 4, 6, 8 or 10 cartons with 10 units per carton. Surplus = cartons × 10 − demand, required ≥ 0 units. Spend = cartons × price, required ≤ INR 4,000. Original four cartons, demand 38, price INR 500 produce surplus 2 and spend INR 2,000. Demand ranges 30–90 by 2, price INR 450–550 by 25. Seed 17, 2,000 attempts allowed, five grid levels and depth 5. No additional joint constraint.

Both methods bracketed demand 40 → 42 at baseline price. Every original failure was a stock shortfall, worst 50 units. No verified interaction. Three alternatives cost 384/384 paired evaluations including originals.

| Cartons | Repaired | Remaining | Newly failing | Total failing |
|---|---:|---:|---:|---:|
|6|36|32|0|32|
|8|32|36|11|47|
|10|0|68|28|96|

Six cartons reduce the worst shortfall to 30 units without exceeding budget. Higher orders can violate the spending cap. No lead time, spoilage, carry-over, demand response or implementation cost was modelled.

### C · Workshop staffing

Cover workload within the labour budget. Crew hours range 5–9 in half-hour steps. Relief choices are 0, 1, 3 or 4 hours. Total hours must be ≤ 12. Coverage = crew + relief − workload, required ≥ 0 hours. Payroll = 100 × crew + 150 × relief, required ≤ INR 1,100. Original 6 crew hours and 1 relief hour at workload 7 yield zero spare hours and INR 750 payroll. Vary workload 5–13 by 1. Seed 43, 500 attempts allowed, nine grid levels and depth 4.

Both methods visited all nine workload ticks. Coverage passed at 7 and failed at 8. All six failures were coverage violations, worst 6 hours. No payroll violation. A single environmental dimension precludes compound stress. Of 20 generated policies, one was excluded by feasibility and 19 were evaluated. The 180/189 evaluations include nine original results. The first ranked policy raised crew hours to 9, retaining 1 relief hour. Payroll becomes INR 1,050. Three failures were repaired, three remained, none were introduced and the worst deficit fell to 3 hours. Productivity effects and implementation costs remain unknown.

## Independent checks and repeatability

The harness checks the baseline and every OAT, search and alternative requirement row against separate fixture-specific Decimal arithmetic, including half-even INR rounding, signed margins, absolute violations and status. It checks adjacency on integer ticks, recounts interactions from observed isolated points and reconciles repaired, remaining and new failures against the paired rows. These independent formulas share the fixture assumptions and cannot validate their realism.

Each domain replays one smallest observed counterexample after reopening its database. Replay includes the baseline and the requested point. The delivery witness at 13,157 orders missed contribution by INR 170. Inventory at demand 42 missed by 2 units. Workshop at workload 8 missed by 1 hour. Complete archived comparisons matched on reload. No selection occurred. Each domain's summary matched across one warm-up, three timing runs and three separately traced runs. No claim is made that every stored key was replayed.

## Local performance

Python 3.12.16, macOS 27.2.1, Darwin 27.2.0, arm64, eight logical CPUs. Three fresh Python subprocesses running import, temporary inventory creation, fixture review, baseline persistence and cleanup took **197.79 ms median (191.83–198.78)** including process startup and exit. OS filesystem caches were not flushed. Browser startup was not benchmarked because server readiness alone cannot establish interactive render time.

Warm measurements use a single interpreter with fresh databases, wall time from perf_counter_ns and one warm-up per case. Execution measures an already compiled suite including authorization checks. Paired time includes its own search. Archive includes comparison, branches and witnesses. Reopen includes validation and comparison equality. Replay uses an open store. Oracle checks outside these operations are excluded. Each cell below is median [minimum–maximum] over three samples.

| Elapsed milliseconds | Delivery | Inventory | Workshop |
|---|---:|---:|---:|
|execute|0.83 [0.83–1.53]|0.52 [0.52–0.55]|0.64 [0.61–0.71]|
|oat|441.65 [420.69–698.27]|22.92 [22.31–23.22]|7.18 [6.93–7.22]|
|search|573.07 [426.10–597.93]|61.85 [61.08–65.16]|7.25 [6.92–8.18]|
|paired|678.97 [598.89–719.31]|81.39 [80.93–81.40]|35.86 [35.80–36.12]|
|archive|205.10 [168.91–218.91]|24.63 [24.44–25.20]|32.21 [32.04–32.29]|
|reopen|267.03 [183.94–387.20]|20.42 [20.27–20.79]|12.40 [12.39–12.56]|
|replay|9.41 [4.77–56.38]|2.96 [2.96–3.05]|3.53 [3.43–3.59]|

| Python-tracked peak MB | Delivery | Inventory | Workshop |
|---|---:|---:|---:|
|execute|0.056 [0.056–0.056]|0.036 [0.036–0.036]|0.042 [0.042–0.042]|
|oat|4.373 [4.373–4.373]|0.379 [0.374–0.390]|0.176 [0.173–0.176]|
|search|4.760 [4.760–4.760]|0.895 [0.877–0.923]|0.178 [0.174–0.178]|
|paired|16.866 [16.866–16.866]|2.268 [2.246–2.292]|1.036 [1.004–1.041]|
|archive|16.701 [16.701–16.701]|1.847 [1.847–1.847]|1.015 [1.015–1.022]|
|reopen|30.970 [30.970–30.970]|3.382 [3.381–3.388]|1.792 [1.792–1.795]|
|replay|0.190 [0.190–0.190]|0.116 [0.116–0.117]|0.143 [0.143–0.143]|

Allocation profiling starts and stops tracemalloc around each measured operation in separate repetitions. MB uses 1,000,000 bytes. Peaks exclude pre-existing objects and may omit native, SQLite and browser memory. They cannot be summed to derive process RSS. Small sample sizes, scheduling, caches, one machine and synthetic workloads limit interpretation. No throughput, concurrent user or production capacity estimate follows.

## Reliability evidence

The full offline suite passed 636 tests (628 previous and eight new). The laboratory subset passed 92. Package integrity and all seven verification scripts passed. The tests exercise defined failure paths, without establishing immunity to every failure.

| Check | Evidence |
|---|---|
| Pending generated models and scenarios cannot confer execution rights | Decision tests reject stale or missing model reviews. The compiler requires individual plan, model, scenario, component and link receipts. The inventory verifier blocks pending execution. |
| No numerical propagation through qualitative links | `engine/inputs.py` resolves explicit overrides and revalidates graph references. The scenario verifier produced 11 pending scenarios across eight categories. |
| Invalid IDs, unknown references and failed receipts | `test_scenario_identifiers.py` exercises reserved IDs, duplicates, unresolved components, ambiguous nodes and unchanged history after rejected output. Studio tests check one-shot feedback. |
| Authorization across operations | Search and mutation verification checked budgets and approvals. Functional checks reopened reports and blocked replay after another connection revoked authorization. |
| Persistence and recovery | Seven versions, 54 audit events, 271 counterexample keys and eight detailed witnesses. Rollback and fingerprints passed. An interrupted backup left no destination. Inherited math, search, mutation and replay were blocked. Fresh fixture reviews worked only in the recovered copy. |
| Version selection | The harness verified archive equality after reopening and no automatic selection in all three workspaces. Persistence tests cover branching and explicit adoption. |

### Generative evidence is separate

Historical total **eight** Gemini requests, zero during this evaluation. Prior live dashboard model discovery omitted demand from inventory surplus. Correct structure does not establish useful business math. A later scenario attempt returned HTTP 503 and another used a reserved ID. After restricting the provider catalogue, one successful live scenario submission used deterministic hypothetical inventory models. Two pending hypotheses had three links. One largely restated a policy change. This small, mixed history cannot estimate model accuracy or provider availability. All numerical comparisons in this study use reviewed fixture models.

## Public release assessment

Scope is source inspection and offline regression evidence. No public endpoint was created. Current loopback binding and ignored files support local use. They do not grant user isolation.

| Surface | Current behaviour and public risk | Required boundary before exposing a service |
|---|---|---|
| Identity and review | Reviewer references are unauthenticated. Visitors with UI access could issue approvals, revoke them, execute or select versions. | Remove write and execution routes from a public viewer. Private multi-user use needs authenticated principals and server-side per-object role checks. |
| Sessions and SQLite | Entering a workspace clears Streamlit session state, but workspace enumeration and history use one shared local directory. Revocation checks do not verify ownership. | Never mount private workspaces. For an interactive service isolate a worker and disposable data directory per visitor with enforced access and cleanup. |
| Files and exports | SQLite is unencrypted. Journals, temporary copies, screenshots and reports can disclose content. Git exclusions alone cannot prevent packaging or serving them. | Build from an explicit synthetic allowlist. Exclude data, secrets, environment files, caches and VCS metadata. Provide no directory browsing or arbitrary download paths. |
| Credentials and live generation | Local settings read the environment and project file. A single guarded request per explicit submission still permits repeated submissions across sessions. | Omit live providers, credentials and outbound connectivity in the public build. Hiding buttons alone would leave server authority intact. |
| Uploads | The 2 MiB transport ceiling and 256 KiB strict configuration decoder constrain individual files. User content can still be sensitive, malformed or repeatedly submitted. | Disable uploads in the demonstration. Any future import service needs per-user quotas, bounded parsing and isolation. |
| Resource consumption | Per-run limits, record size and SQLite page caps do not impose a global CPU, connection or aggregate disk budget. | Prefer precomputed results. If ever hosted dynamically, enforce admission, concurrency, CPU, memory, time, storage and request limits outside the UI. |

**Recommended zero-additional-cost demonstration.** Distribute only this reviewed report and an allowlisted synthetic results snapshot as a static portfolio artifact through an existing free channel or present them locally. For interaction, offer a downloadable local-only exercise in a clean, credential-free environment with synthetic inputs and an ephemeral workspace. A public static viewer needs no Python service, database, uploads, reviewer actions or Gemini access. Before publication, check the final bundle for private paths, credentials, executable markup and runtime files, inspect rendered labels as escaped text, and verify no external calls or write endpoints. No paid infrastructure is assumed. The current Streamlit process should remain local.

## Replication check

A second invocation in a fresh interpreter reproduced the complete deterministic JSON byte for byte. Its SHA-256 digest was
`90e4acd602fd38ba0e1bacb23bd362df3c74c118b3faf973469dcc2947f056de`.

The original measurements above remain a separate series. The repeat used the same local environment and protocol. Cold inventory took 185.38 ms [182.26–194.17]. The delivery search median changed from 573.07 ms to 403.40 ms even though numerical outcomes matched. Use the measurements to describe local cost, not stable latency guarantees. The ignored benchmark file holds the latest run.

| Repeat elapsed ms, median [min–max] | Delivery | Inventory | Workshop |
|---|---:|---:|---:|
| execute | 0.83 [0.80–0.84] | 0.51 [0.47–0.53] | 0.67 [0.61–0.70] |
| oat | 408.45 [406.24–409.37] | 21.37 [21.08–21.78] | 6.81 [6.80–7.26] |
| search | 403.40 [402.51–403.97] | 57.35 [56.96–89.25] | 6.81 [6.60–7.19] |
| paired | 601.20 [599.10–618.96] | 77.64 [77.36–78.25] | 33.81 [33.75–33.91] |
| archive | 168.20 [167.37–168.87] | 24.25 [24.00–24.70] | 30.19 [29.82–30.79] |
| reopen | 184.10 [182.88–189.59] | 20.04 [19.84–20.26] | 12.06 [11.66–12.07] |
| replay | 4.86 [4.73–4.96] | 2.85 [2.82–2.93] | 3.13 [3.11–3.46] |

## Interpreting later checkpoints

The counts above identify the study revision. The published source snapshot at `f7330e7` subsequently passed 797 tests. The separate private recovery milestone passed 825 offline tests. These suites overlap. Simulated provider and storage responses verify application behavior under specified inputs. They do not establish live model reliability, live database policy enforcement or operational resilience. The public showcase only presents precomputed observations. The [user guide](field_guide.md) explains how to reproduce experiments in the local laboratory.

## Independent tutoring exercise

This additional hypothetical browser exercise used the private staging UI with an offline account and RPC double. The local mathematical and persistence engines ran without a provider request. The browser created the inputs, built the calculation, recorded an unapproved qualitative scenario, reviewed the 15 numerical run inputs individually, ran a search, requested replay, compared alternatives and displayed both report formats. Width checks covered the guide and history at 390 × 844, and history at 1440 × 990. They do not establish complete mobile compatibility.

Balance in hours equals available tutor time minus classes minus support. At 100, 60 and 30 hours, the balance is 10 hours against a minimum of zero. The control spans 90–110 by 5. Classes span 50–80 by 2 and support spans 20–50 by 2. The 96 observations included 60 passes, 36 failures, no invalid or incomplete results and eight verified interactions. Local pass-to-fail brackets were 70 to 72 class hours and 40 to 42 support hours, holding the other demand at baseline.

| Tutor hours | Repaired | Remaining original failures | New failures |
|---:|---:|---:|---:|
| 90 | 0 | 36 | 36 |
| 95 | 0 | 36 | 22 |
| 105 | 10 | 26 | 0 |
| 110 | 25 | 11 | 0 |

A separate offline check compared each alternative outcome against direct subtraction. The paired run consumed 480 evaluations including the original. There is no payroll model or evidence that extra hours can be staffed. No option was adopted. The exercise is separate from the three-domain benchmark and its immutable JSON artifact.


## Release scope

The local checkout passed 825 automated tests and 92 laboratory checks. The public source snapshot passed 797 tests and 92 laboratory checks. The suites overlap. The public documentation update changes no executable files.

Private live checks confirmed two distinct sign-ins, gateway access, logout rejection, concurrent session exclusion and selected ownership checks. Policy inspection confirmed owner-based row security. The live browser exercise stopped before completing the independent decision. End-to-end cloud persistence and replay, quota ceilings, natural expiry and managed restore behavior remain unverified. Public application hosting is deferred. The tutoring results above came from the offline exercise.
