# DOMINO architecture

## Phase 1 specifications

Use Specification.model_validate_json in schemas/decision_test.py at ingress.
Strict JSON arrays become tuples. Individual models validate structure.
The enclosing specification checks identifier uniqueness, variable references,
metric names, override bounds and scenario scopes. Revalidate after any changes
to nested mappings. Frozen records provide shallow immutability only.

- schemas/evidence.py defines strict records, trimmed text, finite numbers and provenance labels.
- schemas/decision.py holds decision facts and assumptions. Missing values and
  bounds remain null. Bounds are inclusive. Incoming approval defaults to false
  and true is rejected. Evidence labels and bounds are caller assertions.
  Only trusted human input should supply approved bounds. Phase 2 tracks separate review records.
- schemas/model.py accepts constants, variable leaves and binary arithmetic
  with +, -, *, /. An iterative check caps depth at 16 including the root
  and size at 127 nodes. Expressions remain data. Phase 4 checks units at compilation and division safety during evaluation.
- schemas/decision_test.py describes comparisons against input variables or
  model outputs. The scope all covers every scenario. Overrides replace named
  inputs for that scenario. Warehouse capacity compares projected orders directly.
- config.py reads optional settings on demand. Environment values take precedence.
  Dotenv interpolation is disabled. The key is masked and excluded from serialization.
  Keep secrets out of decision data, logs and validation reports.

## Phase 2 discovery

DiscoveryInput holds the original decision, optional context and up to 32 facts.
Each fact has a source such as a JSON pointer into the original fixture.
The caller is responsible for the source mapping. The application preserves
these records separately from the generated Draft. Facts supplied as projections
remain projections. The example withholds scenario overrides and reference outputs.

Provider.generate receives serialized data and a repair flag. MockProvider
replays scripted responses. GeminiProvider lazily creates an official SDK
client with an explicit key, model and endpoint. The system instruction treats
user content as data. Gemini receives a separate flat schema.
The adapter reconstructs each tree before strict domain validation.

Discovery accepts at most 16 KiB of serialized input and 64 KiB of response
text, eight models and 32 entries per other list. Duplicate JSON keys, extra
fields, invalid trees, identifier collisions and unknown references fail validation.
Only DiscoveryResult links the draft to original facts. Never trust Draft alone.
Phase 1 expression limits apply. Constraints are proposed text for review.

### Evidence and review

Only structured inputs provide user_provided values. Unknowns retain null
values, with optional separate ai_hypothesis estimates. Assumptions and bounds
allow only ai_hypothesis or unverified_assumption. Discovery cannot assign
evidence_supported or calculated. Model constants, prose and causal claims
remain hypotheses. Schema checks cannot prove truth, units, sound business
logic or resistance to misleading prose. Review before use.

Create one Reviews instance per assignment. Only trusted application code
calls decide(item, "approved") or decide(item, "rejected"). The latest decision
is keyed by type and identifier and applies only to the recorded SHA-256
fingerprint of the complete serialized proposal. A changed proposal is pending.
Use trusted_bounds for reviewed bounds. Discovery never populates approved_bounds.
Recreate the registry when input context changes. Reviews are in memory, without
authenticated identity, durable history or persistence.

### Request policy

A fresh Budget charges before every provider attempt, including failures.
By default invalid output permits one regeneration from the original data with a repair
instruction. The SDK uses a 30-second HTTP timeout, one attempt, one candidate,
8192 output tokens and disabled automatic function calling. Transport, credential,
quota and provider failures stop immediately. DiscoveryError exposes a fixed
reason and attempt count. No fallback to mock occurs. The timeout applies to
HTTP operations, not a wall-clock deadline for the whole assignment.

Phase 2 ends with reviewed discovery proposals. Phase 3 adds causal graphs.

## Phase 2.1 Gemini compatibility

The first live request returned HTTP 400 INVALID_ARGUMENT.

> The specified schema produces a constraint that has too many states for serving. Typical causes of this error are schemas with lots of text (for example, very long property or enum names), schemas with long array length limits (especially when nested), or schemas using complex value matchers (for example, integers or numbers with minimum/maximum bounds or strings with complex formats like date-time)

Gemini confirmed excessive constraint states. It did not identify the offending
field. The previous projection of Draft used 22 references, including recursive
Binary operands, three oneOf groups, one anyOf group and six maxItems limits.
Recursive branching combined with bounded lists is a suspected cause. The
projection contained no minimum or maximum numeric constraints.

The standalone response_schema in generation/gemini_schema.py has no references,
alternatives, enum lists or length limits. Compact JSON shrank from 3,618 to
2,015 bytes. Size is a regression indicator, not a measurement of serving states.
The same ten draft categories remain. Facts stay in DiscoveryInput. Missing
quantities omit value, which defaults to null locally. Estimates are optional
hypotheses. Constraints and prose still require human review.

Each model has an identifier, version, output_metric and a flat nodes list.
For example, projected orders divided by warehouse capacity uses these nodes.

```json
[
  {"id":"a","variable":"orders"},
  {"id":"b","variable":"orders_limit"},
  {"id":"c","operator":"/","left":"a","right":"b"}
]
```

A leaf names a variable or supplies a finite constant. Binary nodes reference
two operands by model-local ID, in either list order. References may repeat.
The adapter rejects unknown or duplicate IDs, cycles and disconnected graphs.
In a finite acyclic graph, a single root guarantees that all nodes are reachable.

A topological pass computes expanded size as one plus both operand sizes,
including repeated operands. Depth is one plus the greater operand depth.
Leaves cost one node and one level. Only graphs within 127 expanded nodes and
16 levels are copied into independent tree nodes. Validation takes linear work
in the bounded graph before copying. Serialization also enforces the 64 KiB
response limit incrementally. No expression text is parsed or executed.

The adapter checks raw bytes, duplicate JSON keys, collection and node counts
before building trees. It enforces exact node fields, operators and depth.
Discovery rechecks normalized bytes and runs the unchanged Draft and
DiscoveryResult validators, including finite values, bounds, evidence,
unique domain IDs and source links. Limits apply to both JSON representations.
An expanded tree can exceed the 64 KiB limit even when the wire data fits.
All proposals start pending. No adapter can grant approval.

The verification CLI disables repair. The SDK permits one attempt with
redirects off. A per-call HTTP request hook allows only one HTTPS generation
POST to the configured model at the Gemini endpoint. Offline transport tests
cover rejected requests, redirects and invalid output. Any further live request requires separate authorization.

```sh
env -u GOOGLE_API_KEY -u GEMINI_API_KEY -u GEMINI_MODEL .venv/bin/python -m scripts.test_discovery --live
```

### Live verification and semantic correctness

The project owner confirmed that gemini-3.5-flash-lite accepted the revised
schema on the second live verification. DOMINO reconstructed the free-delivery
response and validated it against the domain schemas. This run consumed one
request, bringing the Phase 2 total to two. All generated proposals remain
pending human review.

| Monthly contribution | Expression |
|---|---|
| Generated proposal, economically incorrect | `(orders * aov + orders * delivery_cost) * margin` |
| Expected fixture relationship | `(orders * aov * margin) - (orders * delivery_cost)` |

Both expressions use permitted operators and known variables. The proposal
adds delivery costs to revenue and applies the margin to both. Under the
fixture assumptions, delivery is an expense deducted in full after applying
the margin to revenue. Higher delivery costs should reduce contribution
when other inputs stay fixed.

Structural validation cannot establish this economic relationship. Human
review must check the sign of each cost and which terms receive the margin.
Future semantic verification could check these relationships against explicit
business rules. The generated formula remains unchanged, unapproved and
unevaluated.

## Phase 3 scenario generation

### Input and trust boundaries

`generation/scenarios.py` accepts a validated Phase 2 DiscoveryResult and
an assignment-local Reviews registry. The scenario context includes original
facts and provenance, missing quantities, warnings, objectives, constraints,
models, assumptions and proposed bounds. Objective IDs o0, o1 and constraint
IDs c0, c1 follow the draft's list order. Each reviewable input carries its
current pending, approved or rejected status. Pending models are context only.
The generator cannot authorize, modify or execute them. Use a fresh registry
when changing the discovery context.

ScenarioGemini shares the Phase 2 guarded client. The dedicated prompt treats
input as untrusted data and requests qualitative failure mechanisms. The
nonrecursive provider schema has two arrays, scenarios and interactions.
The shared request loop checks byte limits and duplicate JSON keys. A strict
Batch rejects extra fields, including approval, evidence claims, numerical
overrides and bounds. The adapter resolves references, derives qualitative
changes and attaches application-owned origin labels. The scenario input and
raw output each have a 64 KiB limit. Normal discovery allows one repair for
invalid output within the two-attempt budget. The live verifier disables repair.

`schemas/scenario.py` keeps Phase 3 separate from Phase 1 numerical scenarios.
A locally constructed baseline uses the original decision's SHA-256 fingerprint
as its reference. The caller distinguishes user inputs from a hypothetical
fixture. All generated relationships and nonbaseline scenarios are AI hypotheses,
including the mock proposals. Every change has a direction and a null value.
Evidence references must name input facts and provide context only. They cannot
verify a causal claim. No probabilities, impact amounts or trusted numerical
limits are inferred.

### Butterfly Effect graphs

Each scenario has a trigger, a horizon, qualitative operational impact,
uncertainty, relevant objectives and constraints, evidence references and
missing-information IDs. Supported categories are baseline, direct consequence,
indirect consequence, delayed consequence, compound consequence, boundary
condition, behavioral adaptation and external disruption. Baseline and compound
categories are reserved for local assembly.

`graph/causal.py` validates a directed acyclic graph rooted at the reserved
node `decision`. Other nodes are original fact IDs, gap IDs, proposed output
metric names or explicitly declared intermediate events. Every intermediate
event must lead to a quantity. Link IDs are unique across source scenarios.
Each link names its cause and effect, the proposed increase or decrease in
the effect, business reasoning, an assumption key and statement, and an
optional short-term or long-term delay. A delayed scenario requires a delay
compatible with its horizon. Multiple causes can converge on one effect.

A topological pass determines the longest path in edges without enumerating
all paths. The builder rejects cycles, unknown or disconnected nodes, duplicate
edges, conflicting directions and inconsistent assumptions. Possible feedback
is text in feedback_limitations only. The graph records a hypothesis and
does not propagate values. For example, the mock suggests that free delivery
could increase order splitting, reduce average order value, increase delivery
cost relative to revenue and reduce contribution.

| Configurable Limits field | Default | Maximum |
|---|---:|---:|
| scenarios including baseline and compounds | 12 | 24 |
| nodes per graph including root | 20 | 48 |
| edges per graph | 24 | 64 |
| depth in edges | 6 | 12 |
| compounds | 3 | 8 |

A response permits at most 23 source scenarios, 24 nominated pairs and 32
entries per reference list. Source scenarios must fit the configured budget
before deduplication. Excess source data fails validation. Compound generation
stops when either the scenario or compound budget is full.

### Compounds and prioritization

`engine/scenarios.py` orders sources by ID and deduplicates equivalent
horizons, objectives, constraints, gaps and sorted causal links including
direction, delay and assumptions. The first ID represents each equivalent
group. This is a structural comparison. Natural-language paraphrases may
still be distinct. Pair nominations resolve to retained IDs. Direct nominations
take precedence over aliases for the same pair.

Only nominated pairs with a shared constraint are considered, in deterministic
ID order. Identical edges merge once. Different statements under one assumption
key, incompatible shared links, contradictory changes, cycles or graph overflows
exclude the pair. Unknown component IDs invalidate the batch. Distinct keys
cannot establish logical compatibility, so humans must check assumptions.
Each joint proposal retains both source IDs, both triggers and its interaction
rationale. It uses the later horizon and higher qualitative impact for review.
No effect sizes are combined. Independence and additivity remain unknown.

Review points sum these factors. The baseline receives zero. Ties use ascending
scenario identifier.

| Factor | Points |
|---|---|
| Referenced objectives | 1 each, capped at 2 |
| Potentially affected constraints | 2 each, capped at 6 |
| Longest path | 1 per edge, capped at 4 |
| Multiple risk factors | 2 for a compound |
| Input grounding | 1 for at least one valid fact reference |
| Information gaps | 1 each, capped at 2 |
| Operational impact | low 0, medium 1, high 2 |

Fact references are a weak evidence-quality proxy. A fixture reference is
still hypothetical. More gaps increase the need for investigation. Model
judgment about impact and relevance can be wrong. The score is an ordering
heuristic with no calibrated probability, loss or breach interpretation.

### Human review and verification

Scenario and link reviews use independent content fingerprints. The baseline
reference is part of both fingerprints. A changed proposal returns to pending.
A scenario decision does not decide its links, inputs or components. Phase 4 additionally requires reviewed numerical inputs for execution.
Reviews remain local, unauthenticated and nonpersistent. Free text still
requires human checking for causal plausibility and economic correctness.

Run the offline checks from the project root.

```sh
.venv/bin/python -m scripts.verify_scenarios
.venv/bin/python -m scripts.demo_scenarios
.venv/bin/python -m pytest -q
.venv/bin/python -m pip check
git diff --check
```

Only with separate authorization, use the existing project-local .env model
and key for one scenario request. Phase 2 context comes from the deterministic
offline discovery fixture. The CLI disables repairs and shares the single-send
HTTP guard, timeout, redirect suppression, disabled SDK retries and sanitized
errors. It never switches models or substitutes mock scenario output.

```sh
.venv/bin/python -m scripts.verify_scenarios_live
```

Phase 3 stops before numerical evaluation and search.

### Phase 3.1 provider compatibility and diagnostics

The provider contract in `generation/scenario_schema.py` is a fixed JSON
object with scenario and interaction arrays. Short string enums constrain
the six generated categories, impact, horizon, delay and direction. Baseline
and compound categories remain local. The prompt includes a compact example,
the decision root convention, global link ID uniqueness and rules for
intermediate events and delays. Context exposes allowed IDs by reference type.

The shared decoder rejects oversized output and duplicate keys. The wire
adapter checks required and extra fields, exact types and enum strings.
It converts JSON arrays to tuples using the local schema before strict Batch
validation. No missing values or relationships are inferred. Graph assembly
still checks references, origins, depth, delay, cycles and conflicts.
Provider batches fail as a unit for incompatible or over-budget nominations.
Local pair exploration can still skip incompatible combinations. Structural
deduplication of equivalent hypotheses is unchanged.

Failures distinguish provider HTTP status, empty text, explicit MAX_TOKENS
truncation, JSON syntax, wire shape, domain rules, references and graph checks.
JSON paths use local field names and original array indices. Unknown property
names are suppressed. Diagnostics may include UTF-8 response text size, a
restricted finish reason and SDK token counts. Syntax errors alone cannot
establish truncation. No raw response, provider error body or input is written
to diagnostics. The live verifier prints a bounded summary on success.

### Phase 3 live verification and limits of validation

The project owner confirmed that the second Phase 3 verification succeeded
with gemini-3.5-flash-lite. Gemini accepted the revised provider schema and
DOMINO validated the response and assembled the graph proposals. The single
request finished with STOP and returned 1,829 bytes of text. Usage was
1,729 prompt tokens and 386 candidate tokens, totaling 2,115.

The offline fixture covers all eight supported categories across 11 entries.
This live run produced four entries across four categories. One direct consequence and one
indirect consequence appeared alongside one locally assembled compound and
the baseline. The eight relationship appearances include
links displayed again inside a compound. All scenarios and links remained
pending human review.

Structural validation checks the permitted shape, references and graph rules.
It cannot establish that a trigger causes the proposed effect, that the
direction or delay is realistic, or that the assumptions hold together.
Reviewers must assess those claims against business evidence. No scenario
was approved or executed during verification.

## Phase 4 decision test compiler

### Contracts and authorization

`schemas/execution.py` defines a Plan for one reviewed decision. Its original
DiscoveryInput holds sourced values. Gaps, models with declared output units,
assumptions, bounds, business rules and any per-order unit annotations form
the execution manifest. Requirement extends DecisionTest with business text,
unit, origin and evidence references. The caller supplies the structured
rules. Prose is never parsed into executable constraints. User requirements,
AI proposals and hypothetical fixtures retain distinct origins.

1. Use `Plan.from_discovery` with a validated Phase 2 result, an output-unit
   mapping and explicit requirements, or construct a Plan directly for an
   independently reviewed dependency graph. The discovery adapter carries
   all proposed models, assumptions and bounds forward. All entries in the
   plan require review even when a particular rule uses only a subset.
2. Use one local Reviews registry per assignment. The application must obtain
   explicit approval for the plan, each exact model and version, every rule,
   assumption and bound. Plan approval covers the baseline facts, units,
   evidence references and complete dependency selection. A different original
   input requires a fresh registry. Changes to plan content require a new plan
   review and invalidate the numerical scenarios bound to the previous plan.
3. Build a NumericalScenario with `plan_ref=Reviews.fingerprint(plan)`, a source
   and explicit Override records. For a Phase 3 hypothesis attach the original
   proposal and its components, if any. Review every proposal, causal link and
   the numerical scenario independently. Changing override values or sources
   changes the scenario fingerprint. An approved compound cannot grant approval
   to its components. Approval does not establish the truth of a hypothesis.
4. Call `domino.engine.compiler.compile_tests(plan, scenario, reviews)` and
   `domino.engine.runner.run(suite, reviews)`. Alternatively use
   `execute(plan, scenario, reviews)` to compile and run immediately.
   CompilationError contains a structured issue for refused compilation.
   The business execution APIs return INVALID on refused authorization.

Compiled suites are frozen snapshots with tuple collections. Tests carry
the baseline reference, rule, transitive model specifications, variable
names, missing inputs and review receipts. The runner revalidates and
recompiles with current local records, compares snapshots and uses only
the fresh result. A copied receipt or modified artifact cannot authorize
execution. Reviews are local and nonpersistent. They rely on trusted
application-side decisions and are not an authenticated identity mechanism.
Callers are responsible for identifying all business requirements and
assumptions. The compiler cannot infer omitted business context from prose.

### Semantic checks and numerical scenarios

`engine/semantics.py` rejects unknown references, duplicate IDs, ambiguous
outputs and cycles. Topological order permits explicit references to other
model outputs. At most 32 models, 32 requirements, 32 facts, 32 gaps and 64
overrides are allowed. Each model retains the depth 16 and 127-node caps.
Only rules scoped to all or the selected scenario apply. No applicable rule
is an error. Tests are sorted by identifier.

Units are case-sensitive atomic names or simple quotients such as INR/orders.
Constants, fraction and ratio are dimensionless. Products and quotients add
and subtract unit powers. Addition and subtraction require identical
dimensions. Inferred output dimensions must agree with the declaration and
the rule unit must match the metric label. No exchange rates or automatic
unit conversions are available. Order quantities are nonnegative integers,
fraction values are in [0, 1], ratios can exceed one, and INR/orders values
are nonnegative. Use signed amounts for metrics such as contribution.
The fixture's aov, delivery_cost and existing_fee are explicitly reviewed as
INR per order using their descriptions. The original fixture remains unchanged.

These checks cannot distinguish every economically incorrect formula.
In particular, adding delivery costs to revenue before applying the margin
can still have valid units. The incorrect Phase 2 proposal remains unapproved
and unevaluated.

`engine/inputs.py` rechecks Phase 3 graph structure, source fingerprints and
compound reconstruction. It rejects duplicate overrides, unknown variables,
conflicting directions and out-of-bounds baseline or scenario values. Bounds
are inclusive. Baseline reference scenarios cannot change inputs. Other
scenarios retain all unchanged values. A proposed change needs an explicit
absolute input, or for a modeled output an explicit changed driving input.
No numerical effects are propagated along causal links. When the baseline is
unknown a supplied absolute value cannot prove a directional claim. Calculated
outputs can disagree with the proposed causal direction. Reviewers must check
these semantic limits. Estimates are never substituted for missing values.

### Interpreter and precision

`engine/interpreter.py` evaluates only number constants, references and
binary +, -, * and / nodes. It supports no text formulas, code execution or
dynamic operators. The low-level evaluate function is for arithmetic testing.
Only the compiler and runner implement business authorization. A compiled
run evaluates each needed model at most once, with at most 96 available
names. Errors use fixed codes for missing inputs, zero division, nonfinite
numbers, unsupported operations and resource limits.

The existing Pydantic Number fields are finite floats. The interpreter
converts their shortest round-trip decimal strings to Decimal. Digits lost
before conversion cannot be recovered. Use exact decimal ingestion in a
future version if upstream data requires more precision. Arithmetic uses
a local 34-significant-digit context with round-half-even. Nonzero input and
intermediate adjusted exponents must remain within -60 to 60. Overflow and
underflow are errors. Intermediate money is never rounded to cents before
another model uses it. INR actuals are rounded half-even to 0.01 at the test
boundary. INR thresholds must already be cent-aligned. Raw evaluations
remain available. Comparison and subtraction use 160 digits to accommodate
the admitted exponent span. Decimal result values serialize as JSON strings.

### Results and severity

`engine/runner.py` returns model traces, resolved values and sources, review
records and per-rule outcomes. Each rule identifies its scenario, business
statement, source, metric, model IDs and versions, inputs, comparator, unit,
threshold and actual, or a structured error.

| Status | Meaning |
|---|---|
| PASS | The comparison holds. The suite passes only when every applicable test passes. |
| FAIL | An evaluated constraint is violated. |
| INVALID | Authorization, compilation, domain or arithmetic failed. |
| INCOMPLETE | Required numerical information was unavailable. |

Overall precedence is INVALID, FAIL, INCOMPLETE, PASS. Separate lists preserve
observed violations, invalid tests and incomplete tests even in mixed results.
Missing scenario changes block the entire numerical case. A missing model
input otherwise blocks only dependent tests. Compilation failures have no
evaluated results.

For lower bounds the signed margin is actual minus threshold. For upper
bounds it is threshold minus actual. Equality uses negative absolute distance
and inequality uses positive absolute distance. Violations are zero on pass
and absolute distance on fail. Strict comparisons and != can fail at exact
equality with zero distance. Always use status to determine pass or fail.
Invalid and incomplete outcomes have null distances. No units are combined.

### Offline fixture verification

The demo pins the reviewed file by SHA-256 and creates separate fixture-only
review records for the plan, both exact model trees, the volume assumption,
three requirements and three numerical cases. A changed file requires new
review. Fixture reviews cannot enter generation or authorize a live plan.
The original numerical compound fixture is independent of Phase 3 generated
compound proposals. Its inputs come directly from the original reference.
The execution plan excludes hypothetical outputs. Only the verifier reads
them back for comparison.

| Scenario | AOV | Cost per order | Contribution ≥ INR 2,500,000 | Delivery ≤ INR 1,000,000 | Orders ≤ 15,000 |
|---|---:|---:|---|---|---|
| Expected | 1,000 | 60 | 2,660,000 PASS | 840,000 PASS | 14,000 PASS |
| Order splitting | 850 | 60 | 2,135,000 FAIL by 365,000 | 840,000 PASS | 14,000 PASS |
| Original compound | 950 | 65 | 2,415,000 FAIL by 85,000 | 910,000 PASS | 14,000 PASS |

All three use a hypothetical contribution fraction of 0.25. The approved
trees compute orders × (aov × margin − delivery_cost) and orders × delivery_cost.
Capacity compares the orders input directly.

```sh
.venv/bin/python -m scripts.verify_decision_tests
.venv/bin/python -m scripts.demo_decision_tests
.venv/bin/python -m pytest -q
.venv/bin/python -m pip check
git diff --check
```

## Phase 5 bounded adversarial search

### Authorization and execution

The public entry points in `domino.search.engine` are
`search(plan, anchor, spec, reviews)` and
`replay(plan, anchor, spec, reviews, point)`. Each invocation has its own
budget. A human reviewer authorizes the exact SearchSpec, including the
plan and numerical scenario fingerprints, evidence, rationale, ordered axes,
joint constraints, strategy version, seed, ranking and resource limits.
Any configuration change requires fresh review. Reviews are trusted local
application state. They provide neither identity authentication nor a
persistent or cumulative quota.

Each new point passes through `domain.py`. Recompilation checks the approved
Phase 4 plan and anchor, including requirements, models, assumptions, bounds
and applicable Phase 3 proposals, components and causal links. The search
checks units, resolved baseline values, permitted drivers and directions,
and existing bounds. It substitutes only approved axes into a fresh input
tuple and runs the Phase 4 runner with its existing Decimal comparisons and
rounding. All other inputs stay fixed. There is no propagation through causal
edges, candidate approval record or change to individual scenario execution.

Axis coordinates are integer ticks from the lower bound. Both endpoints and
the baseline must align. Integer axes require integral values and steps.
Continuous axes are sampled at their explicit resolution. Fixed axes have
one point. Tick and distance arithmetic uses 80 decimal digits and half-even
rounding. Each joint condition uses a separately approved, dimension-checked
input-only expression and a comparison. False conditions exclude the point
before decision testing. An infeasible anchor or invalid condition computation
stops the run. Only declared relationships are enforced. Mathematical
feasibility cannot establish real-world plausibility.

### Sampling and limits

After the mandatory baseline and axis endpoints, lazy streams interleave
single-axis offsets, corners, pairs, a Cartesian grid and pseudorandom
ticks from a local seeded generator. Pair checks also request isolated
controls. Around half the evaluation budget, the engine bisects observed
per-requirement pass/fail brackets along baseline slices. It can retain
multiple transitions for nonmonotonic models. It avoids crossing known
unusable samples. Endpoints describe local observations only.

Refinement prioritizes verified interactions and nearby failures. It tries
resetting each coordinate and then bisects toward a passing reset. New
points go through the same feasibility and execution checks. It stops
starting new refinement seeds at three quarters of the budget, then resumes
the streams. No global minimum or exhaustive coverage is guaranteed.

Each visit consumes an iteration. The ledger caches exact tick tuples,
including infeasible points. Only unique feasible evaluations consume the
evaluation budget, including the baseline, controls and invalid or incomplete
results. Hard ceilings are 8 axes, one million steps per axis, 8 joint rules,
2,048 evaluations, 20,000 visits, 17 grid levels per axis, 24 refinement
steps per bracket or coordinate, 2,048 cached points and 128 detailed
witnesses. Reports cap transitions at 128 and count omissions. The timeout
(up to 120 seconds) is cooperative between visits after baseline. The report
records the stopping reason. A timeout may change coverage. Point limits
bound retention without measuring process memory in bytes.

### Reading and reproducing results

Only a complete feasible FAIL away from the baseline counts as a discovered
perturbation. A failing baseline is reported separately. INVALID and
INCOMPLETE are excluded, including partial failures with missing tests.
A verified interaction needs a passing baseline and a separate observed
all-test pass for every changed coordinate in isolation. This establishes
a numerical interaction only. Sample failure frequency includes the baseline
and describes the sampled points only. An empty successful search reports
“No counterexample found within the evaluated search domain and budget.”

Distance sums absolute changes divided by each nonzero approved range.
Relative changes use signed delta divided by absolute baseline, undefined
at zero. Ranking selects shortest distance, fewest changes, most failed
requirements, verified interactions first or largest violation of one
selected requirement. Ties resolve by distance, changed count and tick tuple.
Worst observations remain separate in each requirement's units.

The compact failure index stores ticks and first strategy for every failure.
Replay a tuple in configuration order with the original approved inputs.
The authorization fingerprint and ticks determine the witness ID. Replay
rechecks the baseline, requested assignment and isolated controls within
a fresh budget. Full retained records include model and input provenance,
metrics, margins, violations and evidence. Rerun the original seeded search
for the original strategy and refinement trace. Generated values always
remain hypothetical.

### Free-delivery exercise

The digest-pinned stress fixture has its own fixture-only reviews and
assumption allowing volumes to differ across cases. The original three
cases are unchanged. Starting from 14,000 orders, INR 1,000 AOV, INR 60
delivery cost and fixed 0.25 margin, search covers 12,000–18,000 orders
in units of one, INR 900–1,000 AOV and INR 60–80 cost in INR 0.01 steps.
The joint envelope orders × AOV ≤ INR 17 million is also hypothetical.
Seed 4105 uses 384 evaluations, 2,048 visits maximum, five grid levels,
depth 16, 768 cached points maximum, eight retained witnesses and 30 seconds.

The smallest observed failure was 13,157 orders with INR 170 contribution
shortfall. At 13,334 orders and INR 989.96 AOV the combined shortfall was
INR 8.34 while each isolated change passed. See the development log for
the full verification summary. Decision repair, persistence, authentication,
dashboards and deployment remain outside this phase.

```sh
.venv/bin/python -m scripts.verify_adversarial_search
.venv/bin/python -m scripts.demo_adversarial_search
```

## Phase 6 decision mutation and persistence

### Decision authority

The approved Plan defines fixed facts, derived metrics and requirements.
SearchSpec axes define environmental inputs even at zero width. MutationSpec
names disjoint Control axes and binds the exact plan fingerprint, baseline
scenario, stress configuration, implementation conditions, optional cost
model, ranking, evidence limitations and budgets. Remaining inputs stay fixed.
The original Phase 6 contract supports subsidy and discount fractions, a per-order service
fee and integer policy codes with explicit name-to-tick mappings. Each must
be an existing input to an applicable test. Codes require an approved model
that gives their numerical values meaning. Reviewers must establish whether
the business actually controls the named input.

The mutation API accepts a plain approved numerical baseline. Cases with
overrides or causal proposals continue through their existing Phase 4/5
workflows. The compiler verifies current model, plan, requirement, assumption,
bound, scenario and environmental search approvals. The mutation engine
checks its own exact receipt, units, resolved initial values, direction,
lattice, declared policy subset and narrower plan bounds before use. It
rechecks authority for each candidate and before returning. No candidate
receives an approval from the engine. All resulting changes are hypothetical.

### Bounded paired experiment

`domino.mutation.engine.experiment` obtains the original search report and
ordered observations directly from the Phase 5 sampler. No caller-supplied
failure list authorizes execution. The optional second search requires its own
approval, preserves the domain and feasibility rules, and may vary the seed
and budget. Both original samples consume budget including repeated controls.
Additional unique assignments are flagged and shared by every policy. There
is no decision-specific resampling. Per-policy decisions about feasibility
cannot remove inconvenient observations from the comparison.

Control priority uses direct or transitive dependencies of failing requirements
and observed transition intervals. Candidate generation enumerates authorized
endpoints or named choices, pairwise combinations, one-tick increments, then
midpoints and neighbors of evaluated alternatives ordered by failures, broken
passes and normalized distance. Duplicate vectors are skipped. Each change
includes previous and proposed values, its parent, strategy, authorization
and IDs of relevant failures. This is a bounded heuristic.

Environmental constraints cannot depend on a control. Separately reviewed
implementation expressions may reference environmental inputs, fixed values
and controls. A failure anywhere excludes the entire candidate. The exclusions
map identifies the failing model and zero-based assignment indices, with -1
for a global condition. An infeasible original aborts the comparison. Optional
implementation cost is a nonnegative INR expression over controls and fixed
inputs. Unknown cost remains null.

Hard limits are four controls, 16 choices per named policy, eight implementation
constraints, 32 proposals and 8,192 decision evaluations. The evaluation
budget includes original searches and complete alternative runs. Feasibility
checks and cost expressions are bounded separately by these counts and the
existing expression limits. The engine reserves the entire paired sample
before starting an alternative. Original failures are tested first. Every
candidate uses the same Phase 4 runner, approved models, thresholds, units
and rounding. The engine substitutes local input copies only.

Rows align with the report's environments by zero-based index. Repaired,
broken and remaining denote FAIL to PASS, PASS to FAIL and FAIL to FAIL.
Per-requirement regressions also capture failures hidden inside an already
failing assignment. INVALID or INCOMPLETE observations exclude the alternative
from ranking. Reports preserve individual margins, changes in the minimum
observed margin and worst violations in original units. Counts describe only
the observed sample. Zero observed failures give no general safety guarantee.

Ranking minimizes failed assignments, newly broken assignments, range-normalized
absolute policy change or explicit cost, or maximizes repairs or improvement
in minimum margin for one selected requirement. Pareto dominance requires
no worse performance on every included criterion and strict improvement on
at least one. Cost and selected margin participate when configured. Missing
cost excludes alternatives from cost ranking. Stable mutation IDs break ties.
No weighted aggregate or automatic adoption is used.

### Hypothetical free-delivery comparison

The separate pinned fixture includes a new plan and an explicitly reworded
business-funded expenditure requirement. The carrier still charges orders
times delivery cost. The business pays delivery cost times subsidy fraction
per order and the customer pays the remainder. Contribution uses AOV times
margin less the business-funded per-order amount, multiplied by orders.
At full subsidy, carrier charges and funded spend coincide. The verifier
compares every requirement result at every original Phase 5 tick before
interpreting the alternatives. The previous expenditure specification
and both original fixture files are unchanged.

The subsidy spans 0.50–1.00 in 0.05 increments. Only the subsidy is
controllable. Orders, AOV, carrier cost and margin are environmental. There
is no elasticity, customer-response or implementation cost model. All six
observed alternatives exchange larger policy changes for fewer failures
and are nondominated under the configured objectives. See the development
log for exact results. Operational feasibility requires separate review.

### Local history and recovery

The mathematical engines do not import SQLite. The History application
interface uses a Storage adapter and the existing Reviews lookup contract.
Database names are 1–64 ASCII letters, digits, underscores or hyphens under
the project data directory. Creation is exclusive. Missing files require
explicit creation. Directory and file modes are 0700 and 0600. The adapter
rejects symbolic links, multiply linked files and unexpected owners, checks
sidecars, disables trusted schema features and keeps SQLite temporary data
in memory. Never put credentials into descriptions or reviewer references.
Recognizable secret patterns are rejected. Free text cannot be guaranteed
free of every kind of confidential data.

SQLite schema v1 is initialized transactionally only for a new database.
The adapter checks user_version, exact schema, page size, integrity and
foreign keys. Future versions require explicit migrations. Unknown or
inconsistent schemas fail closed. New databases have seven tables.

- `decisions` stores original identifiers and UTC creation times.
- `versions` links immutable snapshots to their decision and parent. A root
  uses the reviewed plan fingerprint. Branches use a digest of the parent
  and change fingerprint. Each preserves the plan and proposed parameter
  differences. The current engine branches from a common original.
- `records` stores typed, content-addressed Pydantic JSON. It covers plans,
  model versions, requirements, hypotheses, scenarios, configurations,
  execution reports, search reports, replay witnesses, proposals and
  comparisons. Decimal results use lossless strings. Input schema numbers
  retain their existing Phase 4 types.
- `approvals` is an append-only application history of approval, rejection
  and revocation with sequence ID, target, fingerprint, version, scope,
  reviewer and timestamp.
- `events` records creation, reviews, archived execution and discovery,
  mutation evaluations and explicit selection.
- `restores` marks the last inherited approval ID in a snapshot so copied
  receipts cannot authorize new runs without fresh review.
- `recovery` binds the latest marker, approval and event cutoffs, timestamp
  and expected database name using a checksum. This extends the pre-release
  v1 schema. The exact older six-table layout is recognized for historical
  inspection. It cannot issue approvals or authorize execution.

The adapter uses bound SQL parameters, nested savepoints and foreign keys.
Records are checked before writing and after loading. Comparisons also
validate their assignments, proposal lattice, status, margin, summary and
ranking consistency. A digest detects accidental changes. The main file
is capped at 128 MiB, each payload at 8,000,000 bytes. Per-file limits are
32 comparisons, 64 robustness reports, 512 execution reports, 2,048 full
witnesses and 4,096 records per other type. Writes beyond limits fail
instead of discarding history. Transactions can require temporary journal
space. Use `store.copy_to("snapshot")` outside a transaction for a local
SQLite backup. Open the snapshot and copy to a fresh name for recovery.
Existing destinations are never overwritten. A copy requires fresh reviews.

Only trusted application actions write approvals. A persistent Reviews
instance consults the latest version-specific action and verifies the
stored target. Embedded historical receipts never grant authority. Selection
requires a separate version approval and explicit reviewer action. Branches
start pending. Local reviewer strings are unauthenticated. Checksums cannot
protect against a malicious database owner, file replacement or rollback
of the entire directory. This single-user store has no encryption, tenant
isolation or tamper-proof audit service. No external business action occurs.

### Offline verification

```sh
.venv/bin/python -m pytest -q
.venv/bin/python -m pip check
git diff --check
.venv/bin/python -m scripts.verify_adversarial_search
.venv/bin/python -m scripts.verify_mutations
.venv/bin/python -m scripts.demo_mutations
.venv/bin/python -m scripts.verify_persistence
```

### Phase 6.1 recovery boundary and publication

The old copy routine wrote the source database at the requested name before
committing the approval cutoff. A failure in between left valid SQLite data
with a missing or outdated cutoff. The lookup used zero for a missing cutoff.
That admitted source receipts through the same lookup used by the compiler,
runner, search, replay, mutation, archive and version selection workflows.

New originals install an explicit zero cutoff in the creation transaction.
The persistent lookup checks the boundary on each authorization, even when
a target is cached. It accepts only actions after the cutoff for the exact
version, type, identifier, scope and fingerprint. Missing, inconsistent or
wrong-name metadata denies authorization. Reading historical records does
not require an executable approval. Copied selection events remain history
even if a reviewer subsequently approves the same version again.

1. Validate source identity and reject destination files and sidecars.
2. Create a unique private directory under data with mode 0700 and a 0600
   staging file. Public database names cannot address nested paths.
3. Copy a consistent SQLite snapshot with the backup API. Convert the
   destination to DELETE journal mode, use FULL synchronization and write
   both cutoffs in one transaction. Historical actions remain intact.
4. After commit, check schema, SQLite integrity, foreign keys and exact
   equality of both cutoffs to the highest copied IDs. No existing receipt
   or selection can pass the new filters. Close SQLite, reject leftover
   journal, WAL or shared-memory state and sync the standalone file.
5. Recheck the destination. Create its name with a same-filesystem hard link
   that fails on collision. Remove only the staging file and its own known
   sidecars and private directory. No fallback overwrites an existing file.

Publication is atomic for the destination directory entry. The adapter
rejects multiple links, so the destination may be temporarily unavailable
until the staging name is removed. A crash before publication may leave
an unreachable private snapshot. An interruption after linking may leave
two links and deny opening the completed copy. Preserve the source and
retry with a new name. There is no automatic orphan sweep. Directory entries
are not synced for guaranteed survival of power loss. Filesystems without
hard links fail closed. Checksums detect accidental changes and provide no
protection against privileged rewriting, raw directory rollback or arbitrary
database manipulation. Separate stores do not synchronize subsequent
review actions. Every supported copy establishes a new review boundary.

## Phase 7 · Local Decision Intelligence Laboratory

Streamlit serves app.py on loopback. The lab package separates navigation and local
SVG/CSS assets, page views, Plotly figure builders and a workspace controller.
Decision Studio and Model Review show the exact inputs and version-scoped receipts.
Butterfly Effect loads archived Phase 3 proposals for the offline exercise. Arrows
follow validated links. Only depth has quantitative meaning in the graph layout.
Use the node selector, relationship inspector, 2D view or table for inspection.
No diagram is inferred from an imported plan without attached hypotheses.

Decision Tests uses the Phase 4 compiler and runner. Command Centre runs synchronous
search and comparison tasks on demand. The spinner describes the running operation.
Counts and termination come from completed reports. Standalone search rows and paired comparisons persist independently.
Legacy summary-only searches have no retroactive ledger. Risk Landscape plots requirement margins in their
original units. Missing margins have no 3D coordinate and are available in 2D.
Vulnerability Heatmap groups lattice ticks into at most 12 bins per axis and aggregates
across other inputs. Each ratio counts failures among valid samples in the bin.
Blank cells have no measured ratio. Inspect exact assignments before interpreting a bin.
No interpolation or probability estimate is used.

Mutation Simulator restricts drafts to configured ticks and at most two controls.
Review the narrower specification separately before evaluating. The controller checks
the parent scope again and the original engines check execution authority. Battle Arena
compares matched assignments. The business-funded subsidy exercise omits demand response.
Time Machine reads SQLite version links and events. Selection is an explicit local
action. Local reviewer references provide no identity verification. Stored results
grant no execution authority. Live submission requires an explicit action. There is no remote deployment.

## Phase 7.2 · Authoring and integration

### Workspace boundaries

The launch form and JSON importer use the same Phase 4 plan, dimension analysis,
input resolution and strict Phase 5 and 6 contracts. Inputs are capped at 256 KiB.
Reject duplicate keys, nonfinite values, excessive nesting, unsafe content patterns,
unknown fields and fixture privileges. These filters cannot identify every secret
in prose. Text is data, never code or a path to open. Only restricted expression
trees enter the interpreter. The server derives plan and baseline fingerprints.
Search settings may exist independently. For an additional search the portable
format carries only its identifier, budget and seed.

A human edit creates a new database and root snapshot with the previous plan
fingerprint in its brief. Identical plan content can share a plan fingerprint
across stores. Reviews and historical results stay in the original store, even
when only policy settings changed. Mutation branches remain children in one
store. Switching clears workspace state. Time Machine shows branches of the
current store. Reopen an earlier authored revision from the workspace list.

The approval register includes run inputs, archived proposals, hypotheses, links
and decision versions. The plan binds baseline facts. Individual mathematical
models and requirements still require exact receipts. The UI distinguishes the
latest revocation above the recovery floor from a new pending item. Only existing
persistent review lookups authorize execution. Recovery, fresh approval, separate
version review and selection rules remain in force.

### Discovery

Decision Studio and Butterfly Effect use the existing provider clients and bounded
validators. Each explicit submission previews the business payload and disables
repair. The provider's transport guard still applies. The inventory training case
uses an explicitly labelled mock. Proposal batches preserve source and request
count. Scenario runs link the reviewed context and generated scenario fingerprints.
Unreviewed proposals remain separate from executed plans. Reviewed content collisions
are refused. Supply units and edit the proposal JSON to prepare a fresh revision.
No numerical response is inferred from a causal arrow. Generation uses the Phase 2
original description, context and facts, then a validated discovery batch for Phase 3.

### Persistence and reporting

SQLite stays at schema v1. The existing typed record store admits Brief, Proposals,
ScenarioRun, SamplePage and Ledger as historical data only. No new tables, migration,
reviewable types or recovery metadata changes. Search history and witnesses, groups
of up to 32 assignment rows, and an ordered manifest of at most 64 pages are saved
in one transaction. The existing file and per-record caps still apply. Reads verify
canonical payloads, version, report, configuration, authorization reference, page
order, assignments, requirement outcomes, counts and uniqueness. Replay goes through
the current Phase 5 gate. The explorer uses observed single-axis transitions with
all other axes fixed at the reviewed baseline. Earlier summaries can lack margins.

Executive exports cover the latest stored result of each type in the current
workspace, current review and selection state, and at most 24 recent hypotheses.
Both formats have a 2,000,000-byte limit. Review receipts are omitted. No search
or model evaluation is triggered by downloading. Human-authored limitations
and unsupported effects must be recorded explicitly. Local records provide no
production identity assurance, tamper resistance or real-world guarantee.

### Supported policy semantics

Phase 7.3 adds a plan-declared path alongside the four original control names.
The original closed set supplied unit and policy semantics before plans could
express controllability. Old plans omit the new roles field when empty to preserve
canonical JSON and approval fingerprints. New declarations cover every numerical
fact exactly once. Gaps and derived metrics cannot be declared as controls.

A DeclaredControl is a bounded numerical PolicyAxis with source plan. The application
and mutation authorization gate both require a matching controlled role and explicit
plan bounds. The Phase 4 compiler requires the individual bounds receipts. The
approved mutation fingerprint binds the exact lattice, permitted ticks, implementation
conditions, optional cost and budgets. Environmental axes are checked independently
by search authorization. Legacy identifiers retain their original type and unit
checks. No formula parser or executable control definition was introduced.
Reviewers must still determine actual business controllability. The existing four-axis
search limit and two-control interactive draft limit remain unchanged.

### Discovery and presentation

A successful submission returns only after its transaction commits. The archived
event sequence identifies a particular submission even if content-addressed records
are reused. ScenarioRun links proposal fingerprints to their model context.
Studio consumes a one-shot notice. Butterfly Effect can filter historical batches
by their recorded event. A failed submission creates no success notice. Live
model and scenario controls retain a one-request guard, no automatic repair,
retry, redirect, model switching or fallback. See README for the separate manual tests.

Graph framing uses padded data extents, a dedicated single-edge layout and bounded
marker and cone sizes. Camera state belongs to the exact scenario fingerprint.
Users can inspect the same data in 2D or a table. Streamlit 1.68 accepts only whole
MiB upload settings. A scoped style hides the generic transport hint. Each uploader
displays the actual 256 KiB JSON cap. The original transport ceiling is unchanged.
Both the file-size gate and decoder enforce the smaller application limit.

## Guided authoring

The guide holds a separate per-session draft with stable row keys. Only final
confirmation calls the established workspace creator. Back navigation reuses the
draft. The advanced editor, pinned examples and imports remain independent paths.
The adapter allocates unique quantity names and reserves system and review IDs.
A new measure creates a typed unresolved quantity until a same-unit proposal
supplies the formula. A named input must be chosen explicitly.

The interpretation adapter accepts a bounded flat list of inputs, targets,
missing quantities and unknown relationships, plus clarification questions.
Only the explicit action sends the four previewed fields. The shared Gemini client
uses one attempt without repair. Strict validation checks fields, units, roles,
comparison operators, evidence, text safety and numerical mentions. A matching
number in prose cannot prove its meaning. Suggestions need human selection and
review. Edits to suggested values reset confirmation. No AI objective is accepted.

The existing Fact contract records amounts submitted by the user. The source
and separately reviewable assumption preserve hypothetical or AI provenance.
Unanswered numbers stay null in gaps. Unverified relationships remain notes,
never equations. The existing engine checks units and gates execution separately.
Proposed ranges require explicit limits and increments. Optional policy names
map in ascending tick order. Environmental ranges configure a pending 96-point
search. With controls too, a pending paired comparison allows up to eight
alternatives and 864 evaluations. Control-only limits remain proposals until
an environmental domain exists. Advanced constraints remain in the expert editor.

### Interpretation contract and numerical checks

The provider schema uses one flat suggestion shape with four locally validated kinds. Every entry
has a kind, name, detail and AI-hypothesis evidence. An input requires a unit
and number. A missing quantity requires a unit and cannot carry a number.
Only these two kinds may carry a role. A requirement needs a unit, numeric
threshold and comparison. A relationship has only the common fields.
Questions are plain strings in a separate list. There is no independent
approval, verified assertion or assumption type in the wire format.

The prompt asks for omitted unused keys. Local validation also treats null
as absent for known optional fields. Null cannot satisfy a required field.
Field validators supply controlled diagnostic codes. A single invalid item
rejects the entire batch. At most three validation issues are shown.

Numerical grounding checks local English clauses in the decision, objective
and context. It checks decimal amounts, percentages, grouped digits, metric
words, comparison direction and explicit INR rates. The check is conservative.
Synonyms, complex sentences and unusual units can require manual entry.
A lexical match cannot certify that a number represents the intended metric.
No suggestion grants approval or modifies the original objective.

## Phase 8 · Release boundaries

The [three-domain comparison](evaluation.md) uses the same mathematical and review engines as the laboratory. The [public site](public_demo.md) reads a packaged synthetic observation set. Its JavaScript never opens a workspace or asks the model provider for a response. The public repository and the interactive private candidate have separate source scopes.

The staging candidate places identity checks and admission before mounting a private snapshot. A server-side login binds the provider session to an authenticated reviewer and recovery generation. PostgreSQL policies and a restricted gateway scope stored records to the account. A short admission lease and expected revision fence writes. A signature binds the project, owner, workspace, revision and generation to the bytes. Authentication of an old snapshot alone cannot establish current authority.

Controlled recovery depends on the operator locking a durable local authority before a restore and draining all workers. Old generations move both review and selection cutoffs forward. No automatic database rollback detection is claimed. Independent replicas, stale hosts and replacement of the authority from an old backup fall outside this design. Public service requires independent admission, recovery and identity verification across restarts. Hosted uploads and live provider calls remain disabled.

See the [user guide](field_guide.md) and [limitations](evaluation.md) for supported use.
