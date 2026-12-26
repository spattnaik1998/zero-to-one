# Local operator dashboard

From a private project checkout with the retained build evidence and project virtual environment, run in PowerShell

~~~powershell
.\.venv\Scripts\python.exe -I tools/ops_dashboard.py --sql
~~~

Open the private operator link printed in that terminal. Keep the link private. It allows sign-in until the process stops. The dashboard binds to a random loopback port and uses its own operator session, independent of analyst chat. Use Sign out on shared screens. Stop the process with Ctrl+C to invalidate the link. This local rehearsal does not implement client SSO or remote hosting.

- Refresh checks rereads local evidence. It does not refresh datasets or query provider accounts. Needs review filters the cards to warnings.
- With --sql the Windows identity reads the local active snapshot, research.data_health and ingest.run_status. A mismatch between active and monitored snapshots, SQL failure or insufficient permissions yields Unavailable. There is no silent fallback.
- Omit --sql to use stored O01 data. The display warns after 24 hours from the SQL inspection. This is a dashboard warning interval only. Source freshness follows the database, independently of inspection age.
- Append --check to either mode to print aggregate JSON without starting a server. An unavailable section gives a nonzero exit. Review warnings independently even when every section loads.
- The audit section checks the local build/audit chain. Response time uses separate O07 final2 scripted data and verified test records. The trial cost includes the interrupted attempt. Its historical percentage is not remaining credit or authorization.
- Release status compares the local pointer with O04. This view is scoped to the funding pause and keeps deployment on hold. Reconcile the manifest and obtain independent P03 approval before deployment. O06 retrieval numbers and O03 pilot examples are offline diagnostics.
- For an unavailable card, check permissions and the corresponding retained evidence before relying on it. Do not recreate missing evidence from guessed values. Stop access and investigate any unexpected audit mismatch. No external notifications are sent.

Run tests/test_ops_dashboard.py via tools/fixture_ci.py in a clean checkout with a local browser for the full UI test. Keep the build directory private.
