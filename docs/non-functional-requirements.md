# Non-Functional Requirements — Phase 1

The following six quality requirements correspond to Section 3.3 of the PayLink brief. Each requirement defines a measurable target, a verification method, and its current measurement status on the Phase 1 repository.

| ID | Quality | Measurable target | Measurement method and required report | Phase 1 measurement status |
| :--- | :--- | :--- | :--- | :--- |
| **NFR-1** | Correctness | Zero duplicate charges and zero negative wallet balances during duplicate-request and concurrent-payment scenarios. | Run repeatable same-key retry and concurrent-spend scenarios; report duplicate charge count and minimum observed available balance. | **Not yet measured:** payment and wallet behavior are not implemented in the current skeleton. |
| **NFR-2** | Performance | Sustain 100 payments per second for 60 seconds against mock billers. | Record offered/processed counts, test configuration, duration, payment outcomes, and results in a repeatable load-test report, including latency and completion-rate metrics. | **Not yet measured:** payment endpoints and mock billers are not implemented. |
| **NFR-3** | Resilience | An outage at one biller does not prevent payments to a healthy second biller. | Run an integration scenario with one unavailable and one healthy mock biller; report outcomes by biller and verify isolation. | **Not yet measured:** biller adapters and payment flow are not implemented. |
| **NFR-4** | Modifiability | Adding a biller changes only Biller Integration and configuration; existing payment behavior remains unchanged. | Add a mock biller and record the changed-file diff plus regression-test results. | **Not yet measured:** no biller adapter behavior exists yet. |
| **NFR-5** | Auditability | 100% of money movements have an audit record containing who, when, and why. | Check every top-up, hold, capture, release, refund, and commission movement against its audit record; report missing-record count and denominator. | **Not yet measured:** money-movement behavior is not implemented. |
| **NFR-6** | Testability | At least 70% line coverage on domain logic, measured in CI. | Report line coverage scoped to domain logic in CI; keep this distinct from total repository coverage. | **Not yet measured:** domain logic is not implemented; current health/readiness skeleton test coverage does not satisfy this domain target. |

## Phase 1 Measurement Status Summary

The six targets above cover correctness, performance, resilience, modifiability, auditability, and testability, with defined quantitative criteria. Because the Phase 1 repository currently contains only the FastAPI health/readiness and database migration skeleton, none of the payment-domain NFR measurements have been executed yet. Actual numerical results will be recorded once the domain modules are implemented, without inferring domain metrics from skeleton coverage.
