# Automated API Tests

## Live API audit

From the project root:

```powershell
.\API_TESTING\automated_tests\run_live_audit.ps1
```

This executes live requests against the running Compose stack and writes `LIVE_AUDIT_REPORT.json`.

## Existing unit and integration-style suite

```powershell
.\API_TESTING\automated_tests\run_full_suite.ps1
```

The suite uses SQLite isolation and does not write to the running PostgreSQL database.
