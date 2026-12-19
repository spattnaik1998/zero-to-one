# Research analysis

Each notebook owns its SQL inputs and publishes its tables, figures and summary. Reusable calculations live here. Importing this package requires no database, provider key or output directory.

```mermaid
flowchart LR
    SQL[(Sealed SQL snapshot)] --> Readers
    Readers --> Notebook
    Readers --> Panels
    Notebook --> Hypotheses
    Hypotheses --> Shared[Statistics and transformations]
    Hypotheses --> Results
    Results --> Notebook
    Notebook --> Charts
    Notebook --> Tables
    Notebook --> Summaries
    Summaries --> Report
    Panels --> Files[Four immutable panel files]
    Files --> Recipes
    Recipes --> Shared
```

## Function reference

The [cell inventory](inventory.md) maps each executable cell to its calculation, presentation, inputs and saved artifacts. Cell numbers are zero-based. The notebooks preserve markdown, original order and the research questions.

| Module | Responsibility |
| --- | --- |
| [transforms](transforms.py) | Filing years, successor chains, scale corrections, financial cleaning, H2 competition sample, disclosure thresholds and SOC mapping |
| [statistics](statistics.py) | Fixed effects, clustered errors, weighted least squares, tail fitting, concentration and empirical distributions |
| [results](results.py) | Collect in-memory tables and display messages. Only publish when the notebook calls publish with a writer and display callback |
| [hypotheses](hypotheses) | Compute intermediate values, summary records and diagnostics. Data-dependent steps take frames, series or explicit reader callbacks |
| [presentation](presentation) | Draw hypothesis figures with the caller's plot library and style adapter |
| [thiel_common](../thiel_common.py) | Compatibility imports, SQL adapters, synthetic fixtures and artifact writers |
| [panels](../panels.py) | Export float_panel, financials, sic_codes and expense_tags with their manifest |
| [recipes](../rag/analysis/recipes.py) | Validate parameters and calculate answers from released panels in the sandbox |

Functions that accept reader callbacks are orchestration steps. Use in-memory fixtures to test them. Pure transformations take data directly. For example, H6 growth_table accepts an annual Series indexed by year and a list of period pairs. H2 margin_bands and H3 new_entrants can run without drawing any figures.

## Shared logic and differences to preserve

| Notebook | SQL inputs | Recipe defaults and constraints |
| --- | --- | --- |
| H1 | SEC float and assets, YC | h1_tail and h1_wealth_creation share end-year coverage, tail fitting, concentration and nearest-year rules. Keep simulation seed 2014 |
| H2 | Census, SEC annual data and SIC | h2_share_margin and h2_industry_margin share the as-filed competition sample. Preserve source order for ties |
| H3 | SEC financials, float, SIC and cash flows | h3_decile_persistence and h3_top_survival rely on successor handling and stable rank order. Preserve the H3 publication exception |
| H4 | Prices and delisted companies | Preserve acquisition dates, cash and share exchanges, calendar and price fallback order |
| H5 | Ritter tables, SEC, energy and prices | Keep IPO weights, exclusions and cohort dates fixed |
| H6 | Economic reader | Drop partial final years. Keep partial historical years and the original exclusion windows |
| H7 | SEC financials and expense tags | h7_intensity and h7_growth share the financial panel and disclosure filters. Missing expenses remain missing |
| H8 | Labor and economic series, OEWS, SOC, O*NET, AIOE | Use complete years, preserve crosswalk totals and employment weights. Preserve the H8 publication exception |

Follow the two references separately. The retained Windows replay is the equivalence target. The published output has known differences. Any new difference requires investigation. Do not replace either reference to make a test pass.

## Regression procedure

Use the project virtual environment from the repository root. Run the SQL commands as a Windows user with read access. The first command writes a unique directory under build and prints its path. The kernel option requires the project's Jupyter environment. Omit that option for isolated script workers.

```powershell
python tools/sql_rebuild.py 4 --kernels
python tools/verify_analysis.py <baseline-directory> <new-directory>
python tools/verify_rebuild.py <new-directory> 4
$env:THIEL_TEST_PANELS = (Resolve-Path <new-directory>/output/panels).Path
python -m pytest tests/test_research_analysis.py tests/test_analysis.py tests/test_notebooks.py tests/test_retention.py -q
```

Use separate build directories. For subsequent changes retain an accepted run before editing. The comparison checks ordered pandas fingerprints including index, columns, types and null counts at selected handoffs, plus all ten source traces. Use matching pandas versions. The artifact verifier separately checks the retained inventory, protected publication, verdicts, numerical values and PDF rendering. Recipe checks allow half a unit in the last published decimal plus a small rounding allowance.

Neither build mode activates a snapshot or updates the assistant release. Keep provider credentials outside the builder environment and the sandbox. Research fixtures and generated evidence belong under build, outside Git.
