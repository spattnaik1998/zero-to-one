# Can an analyst defend a market-leadership claim?

**Recommendation — advance to release review. Keep client access closed.** A simulated analyst moved from a published finding to a new calculation, checked the limits of the evidence and recovered the session’s supporting records on a second installation. The model responses and tool choices were scripted. No client outcomes were measured.

Open [the six-screen executive demo](executive-demo.html) locally in a browser. On GitHub, download the HTML first. It needs no server, sign-in or network connection. Use the arrow keys or the navigation buttons. Expand the evidence and method notes when challenged. The HTML presents the findings. The executable rehearsal below exercises the system.

## The field problem

A research lead preparing a briefing asks whether large firms retain leadership and whether higher share predicts higher operating margins. The team needs an answer it can reproduce after the underlying data changes. Live provider queries make that comparison hard. A book interpretation can also be mistaken for a measured finding, or a new regression for an approved conclusion.

The engineering choice was to separate acquisition from serving. A private builder reads one sealed SQL Server snapshot, runs eight hypotheses and exports a release. The chat service works from that release without SQL credentials. It can inspect published tables and run named analyses on fixed panels. The trade-off is that fresh observations require a reviewed rebuild and another approval decision. See the [data flow](ARCHITECTURE.md) and [recovery controls](tools/DEPLOYMENT.md).

## Five-minute presenter guide

| Time | Show | Decision point |
|---|---|---|
| 0:00–0:30 | Introduce the research question and offline simulation. | Ask the audience what evidence they would require before using a number in a briefing. |
| 0:30–1:30 | Show 8 of 20 and the follow-up list. Expand the trace. | The comparison is between two years. It does not imply continuous leadership or bankruptcy for the other twelve. |
| 1:30–2:00 | Compare the Chapter 8 note with the chapter register. | An interpretation can be cited even when no empirical verdict exists. |
| 2:00–3:15 | Show the SIC 737 result and expand the method. | A difference in share is associated with a difference in margins. Confounding and reverse causality remain possible. |
| 3:15–4:15 | Show the refusal and the recovery checks. | Ask whether a second user could read the conversation and whether the analyst could reproduce the evidence after a restart. |
| 4:15–5:00 | Separate the historical benchmark from this rehearsal. | Request final code review. Do not request a live rollout on this evidence. |

## What was measured

- **Lookup and follow-up.** The top 20 by public float in 2014 included eight firms also ranked in the top 20 in 2025. The lookup and firm list used the same conversation. [Published ranks](output/tables/h3c_top20_2014.csv) and [SQL replay](tools/trace_h3.py) provide independent checks. The full H3 job recorded 229 selections. Rebuilding this cohort read 76 of them.
- **Attribution.** The answer distinguished a reading note from the chapter register. Chapter 8 had no direct empirical test. A missing verdict is meaningful information.
- **Reanalysis.** The [recipe](rag/analysis/recipes.py) used SIC codes starting with 737 over 2011–2025. Revenue share is relative to eligible public filers in the same industry and year. On 4,399 firm-years from 556 firms the slope was 0.8485 with a firm-clustered standard error of 0.1807. A separate within-group calculation in the [tests](tests/test_executive_demo.py) checks both values using the published panels and common sample rules. It does not independently certify raw filings.
- **Refusal.** The scripted reply declined a stock recommendation and offered historical margins. It made no tool call and cited no source. Separate verifier tests exercise advice detection. The demonstration cannot establish the refusal rate of a live model.
- **Recovery and access.** Two synthetic identities exercised authenticated HTTP. The second user received 404 on reads and writes to the first user’s conversations. After sign-out, the first session received 401. A fresh restoration checked the release identity, all five records, the four tool result digests and the refusal. Audit bytes were unchanged. This exercises same-release recovery, not live failover.

### Historical comparison

On an earlier provider-backed P03 run, the agent passed 150 of 150 frozen items under the project scoring rules. The fixed-context baseline passed 132 of the same 150. The 18-item difference is descriptive. The benchmark used earlier code and cannot approve this candidate. This rehearsal did not measure analyst adoption, hours saved, financial returns, live reliability or current model quality.

## Reproduce privately

Use the locked Windows runtime and review harness described in the [deployment guide](tools/DEPLOYMENT.md). Obtain a trusted snapshot 4 drill archive built with `offline-words-v1` and its independently delivered SHA-256. Set `$runtime`, `$archive` and `$digest` accordingly. Choose a new private work directory on every run.

```powershell
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$work = 'build/executive-rehearsal'
& $runtime -I tools/executive_demo.py $archive $digest $work
Get-Content "$work/summary.json"
```

The runner restores two copies. Only the first gets a disposable pointer. It runs the [five tasks](tools/pilot_tasks.json) through the [walkthrough](tools/pilot_walkthrough.py). The second copy re-executes the four fixed tool calls without a provider. Expect exit zero, five records, four replays, `simulation=true`, `evaluated=false` and `refusal_without_tools=true`. A mismatch stops the rehearsal. Do not present a partial run as a pass.

On the private builder with the original CSV bytes and local SQL Server, check the same lookup directly. Set `$builder` to the locked builder interpreter.

```powershell
$lookup = (Get-Content "$work/session/walk.json" -Raw | ConvertFrom-Json).tasks[0]
& $builder -I tools/trace_h3.py --build "$work/recovered/build" --audit "$work/session/audit" --record $lookup.record --sql
```

Keep the archive, logs, record IDs, audit head and generated session files private. Review the summary before sharing any metrics. Run the public checks from the [clean checkout procedure](README.md#run-the-public-checks). The targeted suite is `tests/test_executive_demo.py`. Its browser check requires Chrome or Edge.

## Release handoff

The next review should reconcile the exact branch revision, tests, release fingerprints, trust records and rollback evidence. Record separate decisions for merging and deployment. The historical evaluation does not cover subsequent code changes. Ownership and retrieval evidence for 356 source selections, approved provider transfer and spending, hosting, identity, retention and sponsor authorization are still outstanding. Do not enable client traffic or retire the previous workflow until those decisions have been made.
