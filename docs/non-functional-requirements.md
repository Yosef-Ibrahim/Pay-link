# Non-functional requirements — copied from the supplied PDF

The following requirements and measurement text are copied from page 3 of the
supplied `PayLink-Phase1-Requirements-Design.pdf`. The target and measurement
wording is preserved; line wrapping and table layout are represented as
Markdown.

> The targets below are the six quality requirements in the brief (§3.3). The
> brief requires the team to choose and measure at least six in Phase 1. This
> repository currently has only health/readiness behavior, so the
> payment-related measurements have not been run; results must not be inferred
> from health-test coverage or claimed as complete.

| ID | Quality | Measurable target | Measurement method and required report | Phase 1 measurement status |
|---|---|---|---|---|
| NFR-1 | Correctness | Zero duplicate charges and zero negative wallet balances during duplicate-request and concurrent-payment scenarios. | Run repeatable same-key retry and concurrent-spend scenarios; report duplicate charge count and minimum observed available balance. | Not measured: payment and wallet behavior are not implemented in the current skeleton. |
| NFR-2 | Performance | Sustain 100 payments per second for 60 seconds against mock billers. | Record offered/processed counts, test configuration, duration, payment outcomes, and results in a repeatable load-test report. Define latency and completion-rate reporting with the team before interpreting results. | Not measured: payment endpoints and mock billers are not implemented. |
| NFR-3 | Resilience | An outage at one biller does not prevent payments to a healthy second biller. | Run an integration scenario with one unavailable and one healthy mock biller; report outcomes by biller and verify isolation. | Not measured: biller adapters and payment flow are not implemented. |
| NFR-4 | Modifiability | Adding a biller changes only Biller Integration and configuration; existing payment behavior remains unchanged. | Add a mock biller and record the changed-file diff plus regression-test results. | Not measured: no biller adapter behavior exists yet. |
| NFR-5 | Auditability | 100% of money movements have an audit record containing who, when, and why. | Check every top-up, hold, capture, release, refund, and commission movement against its audit record; report missing-record count and denominator. | Not measured: money-movement behavior is not implemented. |
| NFR-6 | Testability | At least 70% line coverage on domain logic, measured in CI. | Report line coverage scoped to domain logic in CI; keep this distinct from total repository coverage. | Not measured: domain logic is not implemented; current health-test coverage is not evidence for this target. |

## Assessment

These six requirements are appropriate for the PayLink system: they cover
correctness, performance, resilience, modifiability, auditability, and
testability, and each target has a corresponding measurement method. The
targets are measurable and consistent with the brief.

They are **not yet demonstrated as achieved**. The current Phase 1 code is a
health/readiness skeleton, so payment correctness, performance, biller
resilience, modifiability, and money-movement auditability cannot yet be
measured against real behavior. The current 100% unit-test coverage applies
only to the small skeleton and does not satisfy the 70% domain-logic target.
The brief explicitly says to choose and measure six NFRs in Phase 1, so the
team should confirm with the instructor how measurements are expected before
the payment system is implemented, then record actual results without
inventing them.
