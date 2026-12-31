# MVP4 — Public release safety and deployment guide

**Version:** 0.1 — synthetic public research demonstration  
**Date:** 31 December 2026  
**Constitution:** Second Edition (21 September 2026)  
**Scope:** Release the fixed-data demonstration on the existing public Streamlit
app; preserve the MVP3 and original pilot pages. The local research UI is not a
public service.

## 1. Release architecture

Public URL: https://relational-ai-human-pilot.streamlit.app/MVP4

The existing Streamlit app's `streamlit_app.py` launcher discovers
`pages/2_MVP4.py`, which imports only `mvp4_public_demo.main`. The page does
not import or mount `mvp4_app.py`, the local durable-memory interface. The
public page calls `run_exercise(stage)`, whose only parameter is an integer
0–4 and whose request, agreements, project scopes and actions are fixed in code.
The exercise creates a fresh relationship in a disposable SQLite file, opens a
fresh controller and store for each logical session, verifies the matched result
and returns synthetic responses and provenance. The file resides in a unique
temporary directory, cleaned up before return, including ordinary exceptions.

Each UI interaction replays the selected fixed steps. The only custom
visitor-session state is a bounded integer step counter. Refresh, disconnect,
app restart or a new browser session does not create a durable relationship.
A reconnect may retain the current exercise stage at Streamlit's discretion.
The public interface has no free-text input, uploads, account identifiers,
database path control, history export, external model call, or durable visitor
history. Synthetic temporary IDs may change on replay; within each replay
the memory revisions and traces refer to the same relationship.

## 2. Threat review and release boundary

| Risk | Implemented mitigation | Remaining boundary |
| --- | --- | --- |
| Personal or sensitive information in a public database | Fixed synthetic request and agreements; no free-text input, uploads or personal-memory API route | Do not paste personal information into other pilot pages; this review concerns MVP4 only. |
| Cross-visitor leakage | Independent temporary directories and fresh relationship IDs; no cached shared results or persistent database; per-session step counter | Hosting provider has its own infrastructure/session metadata and logging. This is not an audit of hosting infrastructure. |
| Persistent data after withdrawal or disconnect | Synthetic files removed on completion/ordinary exceptions; withdrawal removes eligibility in the actual exercised store | Not forensic deletion; a process crash could leave synthetic temporary files. No real personal data is accepted. |
| Local research history exposed via public route | Separate public entry module and page; no `MVP4_DB_PATH` or local UI import; test sentinel local store unchanged | The local research UI remains localhost-only, unauthenticated and unencrypted; never register it as a page. |
| Prompt injection or external disclosure | No model calls, no free text or executable remembered text; fixed controller rules | Other existing pilot pages are outside this release review. |
| Invalid stage or unbounded work | Strict integer 0–4 validation; bounded four-session replay and bounded trace, no arbitrary input | No claim of service-level availability, rate limiting or denial-of-service resistance. |
| Internal error exposure | Generic on-page failure message; no exception details or local paths shown | Platform operational logs remain provider-managed. |
| Unauthorized adaptation | Existing MVP3 gate unchanged; deterministic matched control and constrained response framing; revision and scope checks | Limited to supported canonical agreements; not general natural-language memory understanding. |
| Misleading demonstration claim | Replay and synthetic-only warning; selected vs applied traces; explicit evidence boundary | Not a demonstration of visitor-specific historical persistence, identity or human agency outcomes. |

An anonymous synthetic demonstration deliberately does not require an account.
Real-data deployment is **not authorized by this release**. It requires
authentication, authorization, tenant isolation, encryption and key management,
retention/erasure/backup handling, monitoring, provider and privacy review,
consent and a separate release decision. Existing MVP3 and the original pilot
are not materially changed or covered by a new security certification.

## 3. Verification and release gates

Pre-release tests run without an OpenAI API key on the baseline Streamlit 1.36.0
and current test environment 1.69.0. Existing MVP3 test
`test_new_situation_does_not_inherit_previous_purpose` now submits the form
input and its button together in AppTest, as the actual UI does. The original
assertions and MVP3 runtime code are unchanged. This addresses the previously
recorded test-harness compatibility failure rather than bypassing it.

Public-page tests cover the four actual transitions, invalid stages,
concurrent isolated runs, successful/failed temporary-directory cleanup,
a sentinel local database that is never touched even if local environment
variables are set, absence of personal-data widgets, full page interaction,
reset and separate browser-session state.

Expected public smoke test after hosting refresh:
1. Navigate to the existing MVP3 page and confirm its normal UI.
2. Navigate to /MVP4 and check the synthetic/replay/data boundary notice.
3. Perform all four fixed actions. Revision 1 and revision 2 should be visibly
   applied in their respective sessions, and withdrawal should restore the
   matched MVP3 control. Reset must return to control.
4. Open a fresh browser session; no prior exercise stage or relationship history
   should be present. If a hosted check fails, do not claim public success.

## 4. Operations and rollback

Deploy via the existing Streamlit Community Cloud app linked to the repository
(the main branch is the integration target; do not change secrets or app
permissions). The public page has no new dependencies. See
[Streamlit: Edit your app](https://docs.streamlit.io/deploy/streamlit-community-cloud/manage-your-app/edit-your-app)
for repository-triggered updates. Actual hosted availability requires a separate
browser verification after merge.

If the public page fails its security or availability gate, remove
`pages/2_MVP4.py` and its live link in a follow-up rollback commit (or revert
the release merge, after checking other changes); the MVP3 runtime and entry
point need not be rewritten. Never roll back by force-pushing the repository.
Keep synthetic data only in the public demo until separate real-data review.

## 5. Evidence boundary

The demonstration establishes a reproducible software behavior on fixed
scenarios. It does not prove persistent visitor identity, continuity across
models or browsers, reduced dependency, lasting human agency, practical
wisdom, or consciousness. The local executable slice and its API/test details
are in [MVP4_IMPLEMENTATION.md](MVP4_IMPLEMENTATION.md); the design contract is
[MVP4_SPEC.md](MVP4_SPEC.md).
