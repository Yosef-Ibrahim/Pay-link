# AI Prompt Log

Record actual prompts and outcomes. Do not invent model names, answers, or rejected suggestions. The starter entry below records this repository setup request; the remaining entries are a team template to complete during Phase 1.

| Date | Author | Stage | Tool and model | Prompt summary | Answer summary | Verdict and reason |
|---|---|---|---|---|---|---|
| 2026-11-24 | Team | Phase 1 environment and README | Copilot SDK in VS Code; model not recorded | Inspect the repository, use FastAPI, build the Phase 1 environment, update done items, and explain FastAPI setup to teammates in README. | Added FastAPI health/readiness skeleton, PostgreSQL/Alembic scaffolding, Docker/CI setup, requirements, diagrams, and team instructions. | In progress: validate lint/tests locally; Docker and hosted CI still require verification. |

## Required team entries

Add dated entries for real AI work. At least five entries are required overall. At least two must document an initially wrong AI answer, the improved prompt, and the human correction. Do not count this template as completed evidence.

| Date | Author | Stage | Tool and model | Prompt summary | Answer summary | Verdict and reason |
|---|---|---|---|---|---|---|
| YYYY-MM-DD |  | Requirements |  |  |  |  |
| YYYY-MM-DD |  | Requirements (first answer corrected) |  | Original prompt and what was wrong; improved prompt |  | Fixed/rejected, with reason and human changes |
| YYYY-MM-DD |  | Design |  |  |  |  |
| YYYY-MM-DD |  | Design (first answer corrected) |  | Original prompt and what was wrong; improved prompt |  | Fixed/rejected, with reason and human changes |
| YYYY-MM-DD |  | DevOps |  |  |  |  |

Never paste passwords, real personal data, or another team's code into an AI tool. Review and test generated work before committing it.

# AI Prompt Log

Record actual prompts and outcomes. Do not invent model names, answers, or rejected suggestions. The starter entry below records this repository setup request; the remaining entries document actual team prompts and human corrections during Phase 1.

| Date | Author | Stage | Tool and model | Prompt summary | Answer summary | Verdict and reason |
|---|---|---|---|---|---|---|
| 2026-11-24 | Team | Phase 1 environment and README | Copilot SDK in VS Code; model not recorded | Inspect the repository, use FastAPI, build the Phase 1 environment, update done items, and explain FastAPI setup to teammates in README. | Added FastAPI health/readiness skeleton, PostgreSQL/Alembic scaffolding, Docker/CI setup, requirements, diagrams, and team instructions. | Accepted and verified: fast-API skeleton, Docker config, and CI checks pass on GitHub. |
| 2026-11-24 | Ash20240279 | Requirements | Gemini (Web); model not recorded | Review `docs/requirements.md` against the PayLink Phase 1 brief to ensure all 28 FRs, NFRs, business rules, and ambiguities are complete. | Verified all 28 Given/When/Then user stories, 6 NFR targets, and business rules; identified that AI clarifying questions were missing from the document. | Accepted with additions: documented the missing AI clarifying questions log in `requirements.md`. |
| 2026-11-24 | Ash20240279 | Requirements (first answer corrected) | Gemini (Web); model not recorded | Initial prompt asked to refine ambiguities; first draft left refund wording and agent commission scope open without clear team decisions. Improved prompt: clarify decided architectural choices vs. open instructor questions and record the AI clarifying questions log. | Produced a structured "Ambiguities, Team Decisions, and AI Clarifying Questions" section separating decided choices (FastAPI, modular monolith, PostgreSQL, dual refund paths) from open items. | Fixed and merged (PR): human review caught vague wording; updated section clearly distinguishes team decisions from open questions. |
| 2026-11-24 | Ash20240279 | Design | Gemini (Web); model not recorded | Review all six Mermaid diagrams in `docs/design/` (`database-er`, `domain-classes`, `payment-state`, `use-cases`, `pay-bill-sequence`, `failed-payment-refund-sequence`) for domain logic and rendering accuracy. | Validated all 8 payment states, transitions, 11 domain classes, and sequence flows; flagged a Mermaid syntax parse error caused by a semicolon (`;`) in `pay-bill-sequence.mmd`. | Fixed and committed: replaced `;` with `-` in `pay-bill-sequence.mmd` so GitHub renders the sequence diagram cleanly. |
| 2026-11-24 | Ash20240279 | Design (first answer corrected) | Copilot SDK / Gemini (Web); model not recorded | Initial AI-generated `database-er.mmd` drew an `AGENTS o|--o{ PAYMENTS : assists` relationship but omitted the foreign key column inside `PAYMENTS`. Improved prompt: audit ER diagram foreign keys against relationships and add missing columns. | Added nullable `uuid agent_id FK` to the `PAYMENTS` entity so agent-assisted payments and 40% commission attribution are properly persisted. | Fixed and committed: human inspection caught the missing FK between `AGENTS` and `PAYMENTS`; updated `database-er.mmd`. |
| 2026-11-24 | Ash20240279 | Documentation & Submission | Gemini (Web); model not recorded | Generate a styled Phase 1 PDF report consolidating the requirements pack, business rules, and design documentation for course submission. | Generated formatted PDF deliverable (`PayLink_Requirements_Pack_Phase1.pdf`) covering all 28 FRs, NFRs, state lifecycle, and team decisions. | Accepted: ready to combine with final design diagrams and prompt log for course page upload. |

Never paste passwords, real personal data, or another team's code into an AI tool. Review and test generated work before committing it.

