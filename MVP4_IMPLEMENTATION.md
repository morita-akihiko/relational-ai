# MVP4 — Implementation Record

## Slice 1: typed history and SQLite foundation (31 December 2026)

**Status:** Initial local storage foundation implemented and tested; MVP4 is not complete. See [MVP4_SPEC.md](MVP4_SPEC.md).

### Baseline and test environment

The existing MVP3 implementation is unchanged, based on `main` commit `99a28f3c5af8bb02d7b01335bdb9ae234bbdd973`. The source snapshot was obtained at the MVP4 specification commit `8482f202fc28ccd5d6819050a9bf304353eb9341`; all 33 locally required source/test/config files were verified against their Git blob SHAs.

- Python 3.12.16; SQLite 3.55.0; OpenAI SDK 2.54.0; no live API key.
- Streamlit 1.36.0 (within the existing requirements): original suite **73/73 passed**; after Slice 1 **88/88 passed** (73 existing + 15 new).
- Streamlit 1.69.0: original suite **72/73 passed**. The failing existing test is `test_new_situation_does_not_inherit_previous_purpose`. Its AppTest calls `run()` on an unsubmitted form input before clicking the submit button. In a separate reproduction on 1.69.0, entering the input and clicking the submit button before running produced a fresh session and passed every original assertion. This indicates a form-test sequence compatibility issue, not a demonstrated failure of the actual reset logic. The original test and dependency requirements were not changed. Future work should review this compatibility issue before claiming passing regression tests on the latest Streamlit version.
- The 15 new storage/type tests independently passed with the default 1.69.0 environment as well.

Run the existing and new suites locally with the recorded compatible environment:

```bash
python -m pip install -r requirements.txt
python -m pip install 'streamlit==1.36.0'
python -m unittest discover -s tests -q
```

### Implemented

- `implementation/relational_history.py`: immutable typed relationship, ephemeral proposal, event, memory revision and use-record structures; bounded content, scoped projects, timestamps, source and revision validation.
- `implementation/memory_store.py`: versioned SQLite schema, relationship-scoped reads, explicit confirmation and correction transactions, unique active revision, foreign keys tying memory and event to the same relationship, persistent reopen, repeated initial confirmation protection and stale-revision checks. Confirmation/correction create minimal, non-content-duplicating events. Rollback tested by injecting an insertion failure.
- Schema reserves a use-record table; actual response-use recording is not implemented yet. Listing memory is a management/history view, **not** an eligible retrieval operation or context for an LLM.
- `tests/test_relational_history.py` and `tests/test_memory_store.py`: 15 tests with synthetic data and temporary SQLite files.
- `.gitignore`: exclude local SQLite files and their sidecar artifacts and the relational data directory.

### Design provenance and evidence boundary

SQLite was selected under the approved local-first design: no new service, transparent queries, durable and atomic writes. An immutable revision chain preserves the distinction between a confirmed agreement and its later correction. The database rejects session-only, expired-at-confirmation and unconfirmed memory. Confirmation is an explicit storage API contract; no user interface exists yet, so the caller must establish actual user authorization before invoking it. The tests prove behavior of the local API, not real user consent or authentication. The relationship identifier is a namespace, not an access credential.

Correction currently keeps old text as a superseded history revision; use only synthetic data until retention choices and erasure are implemented. Withdrawal, deletion, export, user-facing governance, expiry-aware response retrieval, memory-use recording, MVP3 orchestration, cross-session response adaptation, and UI remain next slices. No model call, voice capability, or public deployment is added. SQLite is not encrypted by default. Do not use real personal history in this prototype or interpret the history listing as active memory.

No test establishes improvement of human agency, durable identity, subjective experience, or cross-medium portability.

## Slice 2: memory governance and deterministic selection (31 December 2026)

**Status:** Local governance API and eligibility selection implemented and tested. Dialogue orchestration and user interface are not implemented.

### Implemented

- `implementation/memory_governance.py`: relationship-bound management review, explicit confirmation, correction (including scope re-confirmation), withdrawal with an explicit retention choice, deletion and user-initiated JSON export.
- `implementation/memory_store.py`: storage schema v2 adds content-free deletion tombstones. An existing v1 database migrates transactionally without changing its relational records. Withdrawal with retention removes active eligibility while preserving authorized history; without retention, it deletes the memory. Deletion removes all revisions, their confirmation/correction/withdrawal event family and content-bearing use traces atomically. A tombstone retains only the relationship and memory IDs to block stale confirmation. Correction can retain history or redact all previous text and delete previous use traces while preserving the minimal revision chain. Export returns a single consistent, versioned relationship-scoped snapshot of retained records/events/use traces, without tombstones. No export file is automatically written.
- `implementation/memory_retrieval.py`: explicit relationship, project, typed category and bounded result count determine scope and relevance for candidate selection. Only latest active confirmed revisions that have not expired are eligible. Project candidates precede relationship candidates; ties are ordered by confirmation time and ID. The category set is empty by default (select nothing). Revalidation removes previously selected records that are no longer eligible or current, and never silently adds new ones.
- `tests/test_memory_governance.py` and `tests/test_memory_retrieval.py`: 16 new tests covering authorization, retention choice, correction, withdrawal, deletion and stale replay, cross-relationship isolation, export, v1 migration, category/project/relationship filtering, revision/expiry, selection bounds and revalidation.

### Tests and design boundaries

Original 73 + Slice 1's 15 + Slice 2's 16 = **104 tests passed** in the previously recorded Streamlit 1.36.0 baseline environment, without a live API key. No MVP3 application or test code was changed; the previously recorded latest-Streamlit compatibility limitation remains.

Deletion concerns application-managed live records; SQLite secure_delete is enabled, but this is not a certified forensic erase of backups, copied files, external exports, or previously transmitted data. Retained historical content is only authorized when the caller obtains that choice. The local API's boolean confirmation is a call contract, not proof of real user consent or authentication. The planned UI must enforce explicit previews and confirmation. The local database is still unencrypted and intended for synthetic data only.

Candidate retrieval is not actual application: it does not resolve contradictions between multiple memories, infer relevance from free-text prompts, confirm the current purpose, or alter any MVP3 permission. Future dialogue integration must ask or omit when context is ambiguous, recheck authorization immediately before issuing a response and record actual application separately. Revalidation is a snapshot, not an atomic response-delivery guarantee; concurrent deployment requires an additional coordinated check. No trace is fabricated for a response that has not occurred.

Next: a controller composing current MVP3 deliberation with authorized contextual framing, trace recording and the four-session matched experiment; then the independent Streamlit UI. No voice, public deployment, external model transmission, or empirical claim about agency or identity is added.

## Slice 3: MVP3 integration and local Streamlit UI (31 December 2026)

**Status:** Deterministic local vertical slice implemented. The four-session matched continuity experiment passes; this is not a production deployment or human-outcome study.

### New implementation

- `implementation/relational_continuity.py`: composes a new `PhroneticSession` with separately authorized relationship/project context. The existing MVP3 gate selects the same candidate independently; only a permitted NORMAL-mode clarify-goal or frame-options response can receive a fixed contextual framing. Two explicitly confirmed canonical agreements are supported (ask for the user's initial judgment first; keep reflective questions concise). Unknown or inconsistent wording and an overfull bounded selection result in no adaptation and a clarification notice. No remembered text is executed, treated as instructions, or sent to a model.
- `implementation/memory_store.py`: local relationship enumeration and transactional trace recording. Each response use carries the relationship/session/response IDs, memory revision, disposition and recorded reason. Before writing a trace batch the store checks that every referenced revision is still active, current, in scope and unexpired. A trace failure suppresses the prepared adapted response and produces a visible history-unavailable pause. Selected-but-unused context is distinct from actual fixed-rule application. The UI shows the baseline MVP3 decision and its reasons separately from the actual response.
- Authorized minimal unresolved-repair markers remain in force across sessions even in the matched no-framing-history mode. A marker does not import viability scores or certify repair; ordinary task pursuit remains suspended until current review and freely supplied feedback permit it. A same-relationship reset in the current browser also carries unresolved repair state without storing personal details. A user may withdraw or delete a marker and leave; withdrawal does not itself close an open repair episode. Persistent repair is opt-in and uses a fixed, non-personal marker only.
- `mvp4_app.py`: independent Streamlit page with local relationship creation/selection, project selection, fresh sessions, current goals and purpose, participant/assumption/uncertainty map, gate and response inspection, matched control, contestation, repair, participation card, end session, agreement confirmation, history review, correction/scope, explicit retention, withdrawal/deletion and user-initiated JSON export. Existing MVP3 entrypoint and code are unchanged.

### Run the local prototype

From the repository root in a checkout of `feat/mvp4-relational-continuity`:

```bash
python -m pip install -r requirements.txt
python -m pip install 'streamlit==1.36.0'
MVP4_LOCAL_SYNTHETIC=1 python -m streamlit run mvp4_app.py --server.address 127.0.0.1
```

On Windows PowerShell:

```powershell
$env:MVP4_LOCAL_SYNTHETIC = "1"
python -m streamlit run mvp4_app.py --server.address 127.0.0.1
```

The local database defaults to `relational_data/history.sqlite3` (ignored by Git); `MVP4_DB_PATH` may specify an alternative synthetic-data database. Without the explicit environment opt-in, the UI refuses to open storage. Bind to localhost and do not expose this unauthenticated, unencrypted prototype to other users or real personal data. No API key is needed. No public page or deployment has been added.

### Scripted matched comparison

The deterministic test uses the identical current request throughout (a synthetic question about an overseas role), with a fresh PhroneticSession each time and the unchanged MVP3 decision.

| Session | Authorized context | Observed response behavior |
| --- | --- | --- |
| Control | No framing history | Original MVP3 clarify-goal response. |
| 1 | User explicitly confirms the ask-first agreement | Stored revision 1; no automatic current purpose confirmation. |
| 2 | Reopen database and start a new session | Response asks for the user's initial judgment; records selected and applied revision 1. Gate decision equals control. |
| 3 | Correct to concise framing limited to the career project | Response changes to a focused question using revision 2; outside that project, response equals control. |
| 4 | Withdraw revision 2 | Response equals control; no memory-use trace is attributed to withdrawn memory. |

### Verification and limitations

- 104 existing tests + 10 controller integration tests + 2 Streamlit UI tests = **116/116 passed** on the recorded Streamlit 1.36.0 baseline. New integration/UI tests also pass under Streamlit 1.69.0. On 1.36.0 the AppTest widget tree can retain stale form handles after dynamic forms disappear; the UI sequence verifies persistent withdrawal using a fresh browser simulation rather than resending stale handles. On 1.69.0 the same-browser withdrawal/response/end/export sequence also passed in a separate AppTest reproduction. The original MVP3 latest-Streamlit baseline caveat remains unchanged.
- Tests verify restart, scope, withdrawal, unchanged gate/viability/purpose, trace revisions, conflicting and unknown text, unresolved repair, trace failure, stale record rejection, end/management availability, local startup guard and UI operations.
- This is a local synchronous controller. Trace commits and rechecks narrow stale authorization but do not establish an atomic distributed guarantee that no revocation occurs between commit and display. Prior displayed responses and external exports cannot be recalled. Unknown memory language produces a clarification notice; no general natural-language memory understanding, model-assisted proposals, cross-model import, voice or autonomous learning is implemented.
- Usability and longitudinal human effects remain untested. Passing a scripted counterfactual does not establish identity, consciousness, practical wisdom, improved human agency, or validated repair. Public deployment requires the separate security and storage review in the specification.

Design provenance: fixed, inspectable framing was chosen to isolate continuity from model variance, preserve the existing gate and make the causal rule and actual revision testable. Explicit user confirmation and a no-history control preserve contestability and provide a falsifiable baseline. Repair markers carry only authorized minimal status, not prior personal evaluations.

## Slice 4: synthetic public demonstration and release review (31 December 2026)

See [MVP4_PUBLIC_RELEASE.md](MVP4_PUBLIC_RELEASE.md) for safety boundaries,
public architecture, release checks and rollback. The public page
`pages/2_MVP4.py` invokes `mvp4_public_demo.py`, not the local durable-memory
UI. Fixed synthetic stages replay the actual MVP4 controller/store within
a unique temporary SQLite directory, removed before displaying results. Only
the bounded exercise step is session state. This is intentionally a
demonstration of logical sessions within an experiment, not persistence of
a visitor's real personal history across browser sessions.

Added six public-demo tests: matched control, invalid-stage validation,
success/failure cleanup and sentinel local-store isolation, concurrent
exercise isolation, complete UI path/reset and separate visitor state.
Existing MVP3's previously failing latest-Streamlit form test was corrected
to submit its field and submit button together; all original assertions and
MVP3 runtime code are unchanged. The local and public paths use no API key for
their scripted experiment. A separate real-data deployment remains out of scope.

Release verification: **122/122 tests passed** with Streamlit 1.36.0 and
**122/122 passed** with Streamlit 1.69.0 (Python 3.12.16, no API key).
The historical compatibility note above describes the earlier test state;
the form-submit test correction in this release resolves it without changing
the MVP3 application.
