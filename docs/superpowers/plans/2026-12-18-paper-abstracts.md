# Paper abstracts

## Scope

Add an expandable abstract to every paper row. Use OpenAlex abstracts matched by DOI; show “暂无摘要” when no verified abstract is available. Keep the initial catalog payload small by loading a separate abstracts file on first expansion.

## Tasks

1. Add tests for inverted-index decoding, DOI matching, cached abstract retention, and absent abstracts. Add a batch OpenAlex enrichment step to the daily catalog script and write `site/abstracts.json` atomically.
2. Add a native `<details>` control to each paper row. Load abstracts once on first expansion, set text safely, and show the absence message when needed. Style the control in both color schemes and at mobile width.
3. Update source attribution, run the Python tests and browser checks, generate an initial abstract snapshot, then publish and verify the Pages deployment.

## Review focus

- An OpenAlex response for a different DOI must never be attached to a paper.
- Existing abstracts survive an API outage.
- Missing abstracts and failed lazy loads show a clear message.
- Search and pagination still work after expanding a row.
