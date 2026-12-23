# DOMINO

**v1.0.0 · Local application release.** Run `app.py` on localhost. The public showcase uses precomputed data. Authenticated cloud hosting is deferred.

**Generative Adversarial Decision Testing** · [Explore the interactive showcase](https://kshitijoh.github.io/domino-demo/) · [Evaluation](docs/evaluation.md) · [Architecture](docs/architecture.md)

DOMINO is a local decision intelligence laboratory. Give it a business decision, measurable requirements and plausible ranges for uncertain inputs. It searches for concrete conditions where the decision fails, then compares alternative policies under the **same conditions**.

The [live showcase](https://kshitijoh.github.io/domino-demo/) runs entirely in the browser on precomputed hypothetical evidence. Run the Python application locally to create your own decisions.

Read the [user and engineering guide](docs/field_guide.md), [eight-phase changelog](CHANGELOG.md) and [evaluation report](docs/evaluation.md).

## What makes the approach useful?

A baseline forecast can pass even when small changes together break a requirement. For example, the delivery experiment requires monthly contribution of at least INR 2,500,000.

| Hypothetical conditions | Monthly contribution (INR) | Outcome |
|---|---:|---|
| Original plan | 2,660,000.00 | Pass |
| Average order value falls to 989.96 | 2,624,860.00 | Pass |
| Order volume falls to 13,334 | 2,533,460.00 | Pass |
| Both changes together | 2,499,991.66 | Fail |

DOMINO connects sensitivity analysis, adversarial search, reproducible failure examples and human-reviewed policy changes in one workflow. Many decision support systems also support simulation and optimization. This project measures the contribution of each method on specific experiments.

## How it works

1. **Describe the decision.** The guided wizard separates policy choices, fixed inputs, uncertain quantities and unknown relationships. Manual entry works offline.
2. **Review the model.** Inspect assumptions, units and thresholds. Optional Gemini discovery proposes mathematical models and causal hypotheses for independent review. The advanced editor accepts structured configuration.
3. **Stress-test requirements.** A bounded search records passing and failing assignments, compound interactions and local threshold crossings. Explore observations in the 3D risk landscape and heatmap.
4. **Compare alternatives.** Paired evaluation counts repaired, remaining and newly introduced failures. Inspect trade-offs and observed Pareto classifications.
5. **Reproduce the evidence.** Reopen immutable versions, replay counterexamples under current authorization and export Markdown or JSON reports. Adoption requires a separate human decision.

## Measured results

All three hypothetical decisions passed their baseline tests. Each failed under some evaluated conditions.

| Experiment | Assignments | Failures | Verified interactions | Observed alternative | Repaired | Remaining | New |
|---|---:|---:|---:|---|---:|---:|---:|
| Delivery subsidy | 384 | 271 | 18 | 50% subsidy | 157 | 114 | 0 |
| Inventory replenishment | 96 | 68 | 0 | 6 cartons | 36 | 32 | 0 |
| Workshop staffing | 9 | 6 | 0 | 9 crew hours | 3 | 3 | 0 |

At equal evaluation counts, mixed search found 271 delivery failures versus 210 for one-variable-at-a-time sensitivity. In inventory, isolated sensitivity found more failures (25 versus 19 at 35 evaluations). These are sample counts. They do not estimate failure probabilities or prove a globally optimal policy. The subsidy experiment holds demand assignments fixed and cannot predict customer response.

See the [methodology and benchmarks](docs/evaluation.md) and [machine-readable results](docs/evaluation.json). The public source snapshot at `f7330e7` passed **797 automated tests** and the **92 laboratory checks**. The separate private staging checkout passed 825 tests, including the hosted adapter and recovery fixtures.

## Quick start

Use Python **3.12.16**. Run these commands in a macOS or Linux shell.

```bash
git clone https://github.com/kshitijOH/DOMINO.git
cd DOMINO
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m streamlit run app.py --server.address 127.0.0.1
```

Open [localhost:8501](http://127.0.0.1:8501) and select **Open offline demo** for the delivery comparison. Choose **Initialize Simulation** and **Create a guided decision** for a new workspace. The examples directory contains additional hypothetical configurations.

### Reproduce the checks

```bash
.venv/bin/python -m pytest -q
.venv/bin/python -m scripts.verify_lab
.venv/bin/python -m scripts.verify_functional
.venv/bin/python -m scripts.verify_persistence
.venv/bin/python -m scripts.evaluate_release
```

These checks run offline. The evaluation harness regenerates the evaluation artifact and writes machine-specific timings under the ignored data directory.

## Architecture

| Layer | Technologies and responsibilities |
|---|---|
| Interface | Streamlit, Plotly and local SVG assets for interactive review |
| Discovery | Optional Google Gen AI SDK, Pydantic schemas and bounded expression reconstruction |
| Execution | Python Decimal arithmetic, unit validation and explicit authorization |
| Experiments | Bounded adversarial search, transition refinement and paired policy mutation |
| History | Local SQLite, content fingerprints, transactional records and revocation checks |
| Showcase | Standalone HTML, CSS and JavaScript with a reviewed synthetic snapshot |

The core workflow separates proposed hypotheses from numerical execution. [Architecture notes](docs/architecture.md) describe validation, approval and recovery boundaries.

## Scope and limitations

- Use hypothetical or non-sensitive data. The interactive application is for supervised local use. Local reviewer names are unauthenticated and SQLite files are unencrypted. Do not expose the Streamlit server publicly.
- Gemini is optional. Live discovery requires privately configured GEMINI_API_KEY and GEMINI_MODEL environment variables and may incur provider charges. Review submitted content and provider settings first. Never commit keys.
- Generated formulas need semantic review. Qualitative relationships do not authorize numerical propagation. The latest natural-language interpretation contract has offline coverage and remains unverified against the live provider.
- Hosted account isolation remains under private evaluation. Public interactive deployment is blocked. Only the [six-file static package](docs/public_demo.md) is intended for public web hosting.
