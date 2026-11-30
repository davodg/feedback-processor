# Recovery runbook

Start with `python main.py list` and `python main.py status <import-id>`. Preserve
the original state directory. Do not create fresh keys to bypass an uncertain result.

| Observed state | Next action |
| --- | --- |
| `pending` | Resume using the original API origin and admin account. |
| `sending` / `unknown` | Restore connectivity and resume within the replay window. The original key is reused. |
| `rejected` | Inspect the error and source lines. A payload correction requires a new import; account for previously confirmed batches first. |
| `blocked` | Investigate TTL, clock rollback or integrity errors. Establish remote outcome before reconciliation. |
| `confirmed` / `reconciled` | No replay is necessary; resume skips these batches. |

Use `python main.py reconcile --help` for the response-file and note requirements.
Reconciliation records an operator assertion; it does not verify remote rows or
send feedback. Obtain authoritative evidence before marking a batch reconciled.
If the remote outcome cannot be established after key expiry, retain the unresolved
state rather than risk duplicates by blind resubmission.

Authentication failures: verify account status, role, origin and credentials. A
replacement account with the same username but a different user ID cannot resume
an existing import. Restoring the original identity or explicit investigation is
necessary because idempotency is scoped by user.

Disk errors: stop processing, restore space/access, preserve the journal and check
status before restarting. Never delete the journal as a retry mechanism. A lost
journal requires investigation of remote writes; the CSV alone cannot recover keys.

A held process lock means another process owns the import. Let it finish or stop it
normally; OS locks release when the process exits. Do not bypass locking by copying
the state directory and running both copies.

For backup, stop all writers and copy the entire state directory, or use SQLite's
backup API. Test restoration into a separate directory without running simultaneous
imports. Payloads are sensitive even when reports omit values. Retention, access,
encryption and backups must be configured by the operator.

For the disposable lab, inspect `artifacts/api.log` on failure and run
`make lab-down` to discard the test database. Do not upload raw operational logs or
journals to public issues. CI publishes only coverage and sanitized recovery reports.
