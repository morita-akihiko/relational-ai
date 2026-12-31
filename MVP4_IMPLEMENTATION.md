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
