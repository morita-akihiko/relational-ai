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
