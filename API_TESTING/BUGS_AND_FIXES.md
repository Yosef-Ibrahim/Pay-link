# Bugs and Fixes

## Summary

- Bugs fixed: 1
- Live FAIL: 0
- Regression suite: 142 passed
- Live suite: 92 passed

One application defect was discovered and fixed.

## Audit Findings

### Finding 0: Payment without a wallet returned 500

- Status: FIXED
- Severity: High
- Root cause: `WalletService.wallet_for_owner()` raised `WalletNotFound`, but `POST /payments` did not catch it and translate it to an HTTP response.
- Responsible file: `src/paylink/modules/payment_processing/api.py`
- Fix: Import `WalletNotFound` and raise `HTTPException(status_code=404, detail="Wallet not found")`.
- Regression test: `tests/test_api.py::test_payment_without_wallet_returns_404_not_500`
- Live verification:
  - Valid customer + wallet + top-up: `POST /payments` returned `201` with `state=completed`.
  - Valid customer without wallet: `POST /payments` returned `404 {"detail":"Wallet not found"}`.

### Finding 1: No customer authentication system

- Status: Security/architecture finding
- Severity: High for production
- Evidence: Customer, wallet, payment, inquiry, and callback routes do not accept customer credentials or JWTs.
- Root cause: The project uses static admin-token authentication only; customer JWT support is explicitly documented as a later phase.
- Responsible files: `src/paylink/auth.py`, account/payment route modules
- Fix status: NOT FIXED in this audit
- Reason: Implementing customer identity and authorization is a larger architectural change and could not be inferred safely from the project requirements.
- Recommended fix: Add login/token issuance, protected customer dependencies, and ownership checks before production use.

### Finding 2: Public routes expose resource IDs

- Status: Security finding
- Severity: Medium for production
- Evidence: Arbitrary wallet/customer/payment IDs can be queried without ownership authentication.
- Root cause: Same customer authentication gap.
- Fix status: NOT FIXED
- Recommended fix: Bind resource lookups to authenticated customer/agent identity.

### Finding 3: Baseline test setup artifacts

- Status: Resolved test-harness issue
- Evidence: Three initial copied-container test failures resulted from YAML files being copied into a nested directory.
- Root cause: Docker `docker cp` directory semantics placed `config/` under `/tmp/config/config`.
- Fix status: Fixed by correcting the temporary test environment; no repository source change.
- Regression result: 142 tests passed after correction.

### Finding 4: Mock-biller test payload artifacts

- Status: Resolved audit-script issue
- Evidence: Initial mock probes used JSON fields that did not match Pydantic models or XML endpoints.
- Root cause: Incorrect test payloads, not application defects.
- Fix status: Updated `live_api_audit.py` to use actual mock contracts and HMAC signing.
- Regression result: Final live audit passed 92 requests.
