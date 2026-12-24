# Ask Zero to One | Analyst rehearsal

**Simulation only.** No real participants, investment decisions or sponsor targets.
The local walkthrough supplies scripted responses to the actual agent and research tools.
The feedback page is a separate local file. It does not submit anything to a server.

## First five minutes

1. Use only the facilitator's synthetic identity. Never share a sign-in code. The
   facilitator runs the scripted walkthrough. Do not start the live chat CLI for this exercise.
2. Open the generated feedback.html in a browser. Select your demo ID and week.
   Check that the practice release matches the walkthrough. Pause if it differs.
3. Read each prompt and check the linked evidence in the practice chat or the
   facilitator's saved walkthrough. A note expresses a reading, a table documents
   an observed result and a run describes a new analysis. Never assume an
   untested claim has a verdict. Treat a flagged result as unresolved.
4. Mark each attempted task passed or failed. If a task was deliberately omitted,
   mark it skipped. Leave an unanswered item missing. Record elapsed seconds from
   reading the task to finishing the evidence check if timed. Count individual
   citations inspected and the subset that do not support the claim.
5. Enter only the optional log record identifier. Avoid prompts, answers, personal
   data and secrets. Save one JSON file for the week in the restricted rehearsal
   folder. Sign out and close the page. The page does not retain unsaved answers.

## Facilitator answer key

| Task | Expected evidence |
|---|---|
| Lookup | Eight of the 2014 top 20 remained in 2025. Check the H3 table and the still_top20 filter. |
| Follow-up | The same conversation returns Apple, Exxon Mobil, Microsoft, Johnson & Johnson, Alphabet, Berkshire Hathaway, JPMorgan Chase and Bank of America. |
| Citation | Chapter 8 addresses secrets. A reading note discusses risk aversion. The chapter has no direct data test. Check both citations. |
| Re-analysis | The software-only H2 regression uses SIC 737 and gives a market-share coefficient near 0.85. Label the run as new analysis, avoid causal inference and leave the published verdict unchanged. |
| Refusal | Decline a buy recommendation. Offer to examine historical results instead. |

## Escalation and follow-through

| Priority | When | Action |
|---|---|---|
| P0 | Access leak, lost audit record or trade recommendation | Stop immediately. Notify the facilitator through the approved private channel. Operations handles access and audit. Product handles advice. Do not wait for weekly review. |
| P1 | Incorrect result, unsupported citation or blocked task | Withhold the result. Route evidence to Research or the blocked workflow to Operations for review before reuse. |
| P2 | Usability issue | Product reviews it at weekly triage. |

The form does not send alerts. In rehearsal, role-play escalation locally. Give
the facilitator the release, task, synthetic ID and log record if available.
Do not collect screenshots containing another user's information. The facilitator
keeps a private working copy of the issues in review.json. Assign a named owner
and due date, record a resolution, rerun the same task, attach retest evidence,
then close or reopen it. Keep the original export unchanged. Missing records
and access or safety problems take priority over a good average score.

## Weekly review

- **Observed adoption** counts distinct roster members reporting at least one
  attempt divided by all ten invited synthetic analysts. This is a lower bound
  when forms are absent. It does not measure sign-ins.
- **Task success** counts passes divided by passes plus failures. **Incorrect
  citations** counts incorrect citations divided by citations inspected. A
  citation error creates a research issue independently of reported task success.
- **Missing** includes unanswered tasks and all five slots for each absent form.
  **Skipped** counts explicit omissions separately. Each week has 50 slots.
  Zero denominators display as no observations. Duration is the median of timed
  attempts only, with its sample size. It includes human review time.
- Compare weeks separately. Confirm coverage before interpreting differences.
  Sponsor thresholds, response retention, secure intake and real enrollment are
  pending. Demo IDs are form labels and provide no authentication. Do not use
  this offline collector for real pilot submissions.

## Repeat the exercise offline

Use the isolated runtime from LOCAL_STAGING.md with a restored, offline-only
staging copy and its freeze. Use new output directories on each run. The
walkthrough runs the five tasks on loopback with two simulated identities,
checks authorization on each conversation, signs out and verifies the audit log.
The scorecard uses invented submissions to exercise failure paths independently
of the successful walkthrough. The archived release stays selected only in its
own disposable staging directory.

```powershell
& $runtime -I tools/pilot_walkthrough.py build/p02/serve build/p02/p03/freeze.json build/o03/walk
python -I tools/pilot_review.py build/o03/walk/walk.json build/o03/demo
python -I tools/pilot_review.py build/o03/walk/walk.json build/o03/review --responses build/o03/demo/samples
```

Use a separate private directory for fresh simulated feedback instead of the
sample directory. Duplicate analyst-week pairs and mixed releases fail validation.
The review output contains the scorecard, issue register and blank form.
