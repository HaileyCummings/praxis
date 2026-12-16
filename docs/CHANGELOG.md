# Release changelog

## Release candidate

### Fixed
- The "Coming to Los Angeles 2028?" band on the Officiate page had near-white headings on a light background, because the dark Motion room's heading and ink colors leaked into it. The band now restores its own colors.
- The architecture diagram in the Lab no longer overflows its boxes (Offline, PostgreSQL and the model line).
- Documented that the interactive `/docs` page loads Swagger UI from the jsDelivr CDN.
- Navigating away from a page while its requests were still running no longer raises errors. Each route has a lifecycle: pending reads are canceled, late continuations are dropped, and late DOM writes are no-ops.
- The default SQL query now returns rows for a first-time visitor. The catalog names the curated athlete with the most approved sessions, and the Lab selects that athlete and runs the query on first view.
- `POST /v1/motion/sessions` now compares the event label as well as the rubric, athlete and clip. Same key with a different payload returns 409.
- The license link for all-MiniLM-L6-v2 resolves. The server serves that model's `NOTICE.md` only. Weights and tokenizer files stay private.
- Heading levels no longer skip, controls have accessible names, and touch targets are 44 px or larger on small screens.

### Added
- Cold-start loading state with elapsed time, a retry button and a status-bar message.
- Lab layout: seven sections, a persistent section index, collapsible sections, a back-to-top control and a live count of documented API paths.
- Regression tests for idempotency (same payload, changed payload, photo and motion), the default SQL query, and the injection-style parameter response.
- `docs/THIRD_PARTY.md` (licenses and attributions) and a section in `docs/SECURITY.md` on which layer rejects injection-style parameters.
- Measured-evidence table in `docs/ONE_PAGER.md`, a new competency-map row and a new status-matrix row.

### Changed
- Home page: product thesis first, four product areas as previews, "Engineering by the numbers".
- Learn: the assessment (photo, evidence, next steps, coach decision) comes first. Measurements and model reliability are expandable.
- Motion: larger synchronized views, a live readout, a full-screen mode. Provenance and the math fixture are expandable.
- Field: athlete, event and clip selection, a preview, and a three-step submission status. The API log moved into a developer console.
- Coach: summary counts, trend charts from existing records, and a detailed data view. Tables become record layouts on small screens.

### Unchanged
- No new dependencies. No paid services. No sign-in. Same data model and migrations (0001 to 0005).

### Tests
- 135 passing against PostgreSQL 16 in three consecutive runs (`docs/evidence/test_results.json`).

### Rate limit
- The per-IP limit on public read endpoints is now 240 requests per minute (was 90). Browsing the Lab and the other rooms issues many small read requests, and visitors behind a shared office address could reach 90. The limit on creating sandboxes (15 per IP per hour) and every other sandbox cap is unchanged. Reads still run in READ ONLY transactions with a 3-second timeout.

## Domain expansion
- Added Officiate (gymnastics) and Automotive (vehicle test) beside golf, on the same API, schema, retrieval and review transaction.
- Migration 0006: `domains` registry, `evidence_events`, `v_domain_measurements`.
- New routes for events, annotations, the domain registry, domain criteria and domain clip indexes. `POST /v1/motion/sessions` accepts an optional `domain`.
- Five domain-aware SQL lab queries and a Domains section in the Engineering Lab.
