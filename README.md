# PayLink Phase 1

Phase 1 deadline: **25 November**

## Goal

Prepare a reviewed requirements pack and design pack, then add a Docker and CI skeleton that another teammate can clone and run.

## 1. Repository setup

- [ ] Create a private GitHub repository.
- [ ] Add the instructor and TAs.
- [ ] Protect `main`.
- [ ] Require pull-request reviews before merging.
- [ ] Require the CI workflow to pass before merging.
- [ ] Create issues for the requirements, design, Docker, CI, and prompt-log tasks.
- [ ] Work on feature branches and merge through pull requests.

## 2. Application setup

- [ ] Choose one framework: Java Spring Boot, .NET, Node NestJS, or Python FastAPI.
- [ ] Fix the framework choice for the rest of the project.
- [ ] Create the application skeleton.
- [ ] Add an empty application health endpoint.
- [ ] Add a relational database and migration tooling.
- [ ] Add linter and formatter configuration.
- [ ] Add unit and integration test tooling.
- [ ] Create package or service boundaries for at least these modules:
  - [ ] Accounts and Wallet
  - [ ] Biller Catalog
  - [ ] Payment Processing
  - [ ] Biller Integration
  - [ ] Fees and Commissions
  - [ ] Notifications

## 3. Requirements pack

- [ ] Create `docs/requirements.md`.
- [ ] Summarize the PayLink problem in your own words.
- [ ] Identify stakeholders such as customers, agents, support employees, admins, and billers.
- [ ] Convert at least 25 functional requirements into user stories.
- [ ] Write each acceptance criterion using Given/When/Then.
- [ ] Assign `Must`, `Should`, or `Could` priorities.
- [ ] Keep every requirement marked `Must` in the project brief.
- [ ] Choose at least 6 measurable non-functional requirements.
- [ ] Document ambiguity questions and the decisions made by the team.
- [ ] Record all AI questions in the requirements work.
- [ ] Export or attach the requirements as PDF for submission.

## 4. Design pack

- [ ] Create `docs/design/`.
- [ ] Create a use-case diagram.
- [ ] Create a domain class diagram.
- [ ] Create a sequence diagram for "pay a bill".
- [ ] Create a sequence diagram for "refund a failed payment".
- [ ] Create a payment-state diagram for all transitions in the brief.
- [ ] Create an ER diagram for the planned database.
- [ ] Use Mermaid or PlantUML source files, not only screenshots.
- [ ] Verify that requirements and diagrams use the same names and behavior.
- [ ] Document incorrect AI diagram output and your corrections.

## 5. Docker foundation

- [ ] Add an application `Dockerfile`.
- [ ] Add `docker-compose.yml`.
- [ ] Start the application and a relational database.
- [ ] Configure database migrations to run when appropriate.
- [ ] Expose a health endpoint.
- [ ] Add persistent or explicitly disposable database data.
- [ ] Run `docker compose up --build` successfully.
- [ ] Verify the application starts with a successful health response.

## 6. CI pipeline

- [ ] Create `.github/workflows/ci.yml`.
- [ ] Run the workflow on every push and pull request.
- [ ] Install dependencies.
- [ ] Run the linter.
- [ ] Run unit tests.
- [ ] Run at least one integration test or application test.
- [ ] Report test coverage.
- [ ] Build the Docker image.
- [ ] Make sure the workflow is green before the phase tag is created.

## 7. AI prompt log

- [ ] Create `docs/prompt-log.md`.
- [ ] Add at least 5 dated entries.
- [ ] Name the AI tool and model in each entry.
- [ ] Include the prompt, answer summary, and honest verdict.
- [ ] Include 2 examples where the first AI answer was wrong.
- [ ] Explain how the prompt was improved and what was corrected.
- [ ] Record rejected or fixed AI suggestions, not only accepted answers.

## 8. Final Phase 1 verification

- [ ] Clone the repository into a clean folder.
- [ ] Follow every setup command from this README.
- [ ] Verify Docker Compose starts the application and database.
- [ ] Verify the health endpoint responds successfully.
- [ ] Verify the GitHub Actions pipeline passes.
- [ ] Review every checklist item against the grading rubric.
- [ ] Confirm no password or personal data is committed.
- [ ] Create and push the `phase-1` tag.
- [ ] Upload the required requirements PDF and design/report PDF to the course page.

## Phase 1 acceptance criteria

- [ ] A teammate can clone the repository and start it with Docker Compose.
- [ ] The application, database, and health endpoint start successfully.
- [ ] One automated test runs locally and in CI.
- [ ] CI builds, lints, tests, reports coverage, and builds the image.
- [ ] Requirements contain at least 25 prioritized stories.
- [ ] At least 6 non-functional requirements are measurable.
- [ ] The design pack contains all required diagrams.
- [ ] `main` is protected and pull requests are used.
- [ ] The prompt log contains at least 5 entries and 2 corrected wrong answers.
- [ ] The `phase-1` tag contains every required deliverable.
