# DOMINO static demonstration · review package

The deployment root is **public_demo only**. The local laboratory, its credentials, application source, databases, approvals and uploads are outside the site. Do not serve the repository root or expose Streamlit. Visitors can inspect all data shipped to their browser, including observations hidden by filters.

## Exact file allowlist

| Path under public_demo | Purpose |
|---|---|
| index.html | Page shell and restrictive content security policy |
| demo.js | Local navigation, filtering and SVG rendering |
| lab.css | Graphite & Copper styling and responsive layout |
| snapshot.js | Synthetic numerical snapshot in a single constant |
| mark.svg | Reviewed local DOMINO mark |
| chain.svg | Reviewed local domino artwork |

No other files or directories are permitted. No browser automation, build tooling, private screenshots or deployment credentials belong here. Recheck the manifest before every publication. Run from the DOMINO root:

```sh
.venv/bin/python -m scripts.public_snapshot
.venv/bin/python -m pytest -q tests/test_public_snapshot.py
shasum -a 256 -c docs/public_demo.sha256
.venv/bin/python -m http.server 8502 --bind 127.0.0.1 --directory public_demo
```

Use an unused loopback port. Visit http://127.0.0.1:8502/ and stop the preview with Ctrl+C. The last command serves static files only. No Python runtime or server process is included in the package. The verifier checks the exact path set and rejects symbolic links and hard links. The checksum manifest records this reviewed version. Review changed assets before updating checksums.

## What the numbers mean

Phase 8.1 commit b5119fe contains the [evaluation](evaluation.md). The demo records its 636-test milestone and eight historical Gemini calls. It sends no live requests. Benchmark medians come from the replication table in that report. The chart data comes from the three hypothetical fixtures. The offline verifier checks the evaluation digest and recreates authorized observations in disposable temporary stores under ignored data/. It checks each aggregate against the corresponding deterministic search summary. The full evaluation JSON is excluded from the site.

The public snapshot projects only objectives, synthetic facts, requirements, environmental axis names, ordered numerical rows, interaction counts, observed boundaries, matched comparison counts, policy deltas and limitations. Each row contains an input array in axis order, actuals and signed margins in rule order. The first row is the passing baseline. Negative margins indicate failure for the inclusive thresholds in these three cases. No decision formulas run in the browser. The four compound witness rows and both endpoints of every boundary are observed samples. Chart coordinates are scaled per axis. Dragging changes projection only. Some points can overlap. Use the assignment selector to inspect each matching failure.

The controlled search found 271, 68 and 6 failing assignments in delivery, inventory and staffing. Each policy compares the same environments. The matched inventory comparison uses the first 35 observations, where the isolated sweep found more failures. Numerical failures are conditional on the assumptions. They do not establish probabilities or causal effects. Historical live discovery evidence is separate from the demonstration data.

## Future GitHub Pages publication · requires separate approval

1. Use a GitHub account with permission to administer a **separate, empty, public demo-only repository**. Confirm that Pages from a public branch is included at zero cost for that account and allowed by its organization. Check the [Pages overview](https://docs.github.com/en/pages/getting-started-with-github-pages/what-is-github-pages) and [publishing source options](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site) before proceeding. If unavailable or billable, stop and keep the local preview. Do not assume private repository support or private site visibility.
2. After explicit release approval, create the separate public demo repository without a README, licence or template. Never change the DOMINO source repository's visibility or import its history. Review public commit attribution and use an appropriate privacy-preserving author email.
3. Use the empty repository's upload page to add exactly the six files above to the root of its main branch. Upload the contents, without the containing directory. Review the six paths before committing. No secret, custom domain, user-provided workflow or build command is necessary.
4. In the demo repository open Settings → Pages → Build and deployment. Select Deploy from a branch, choose main and /(root), then Save. Check the provided HTTPS URL, normally https://OWNER.github.io/REPOSITORY/. The package uses relative resource URLs and hash navigation.
5. Confirm that all six files match the reviewed hashes, all eight sections work, and the network panel contains only intended site assets. The host may retain access logs. No third-party analytics are included by DOMINO. If paths or content differ, unpublish and review.

No repository was created and no site was published. The shared local application remains unsuitable for public access.

## Browser evidence

Local Chromium 161 tested the allowlisted site at 1440 × 990 and 390 × 844, with reduced motion emulated on mobile. Both runs checked navigation, domain changes, an empty requirement filter, capacity failures, drag and keyboard rotation, the combined shortfall, seven intervals, 28 policy options, inventory comparison, document width, images, console and outbound requests. The private screenshot directory is data/phase8-public-demo/. Real touch devices, assistive technology, Safari, Firefox and external hosting were not tested.
