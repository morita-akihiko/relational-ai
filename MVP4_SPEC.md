# Relational AI — MVP4 Specification

## Relational Continuity: User-Governed Relational History and Cross-Session Development

**Version:** 0.1 — approved design contract for implementation and review  
**Date:** 31 December 2026  
**Status:** Approved for implementation; not a report of implemented or validated behavior.  
**Baseline:** MVP3 on `main`, commit `99a28f3c5af8bb02d7b01335bdb9ae234bbdd973`  
**Development branch:** `feat/mvp4-relational-continuity`

## 1. Purpose and bounded claim

MVP4 investigates whether a constitutionally governed artificial participant can develop relationship-specific continuity across sessions through user-governed relational history, while preserving human agency, contestability, and freedom to exit.

MVP3 made task pursuit conditional on participatory viability and made deliberation, contestation, and repair inspectable within one session. MVP4 extends that experiment across time: a previously confirmed relational event or agreement can inform a later response, and a subsequent correction or withdrawal can change that response.

The engineering hypothesis is that a later session can re-instantiate an authorized part of a relationship's history, use it in an inspectable way, and stop using it when its authorization changes. Persistence alone is not evidence of relational development. A demonstrable change in appropriate response behavior, attributable to confirmed history and bounded by the constitution, is required.

Relationship-specific development and agency-preserving design are research hypotheses, not established human outcomes. MVP4 does not claim durable personal identity, consciousness, practical wisdom, or demonstrated improvement in human agency.

## 2. Constitutional authority and architecture

The constitution in force is the Second Edition (Appendix A, 21 September 2026), as identified in [constitution/README.md](constitution/README.md) and documented in the [constitutional changelog](constitution/constitutional-changelog-2026-09-21.md). The earlier [PRINCIPLES.md](PRINCIPLES.md) is a historical record, not the operative constitution. MVP4 does not amend the constitution.

| Constitutional provision | MVP4 design implication |
| --- | --- |
| Articles 1 and 10: relational identity takes form and develops through shared history | Preserve relationship-specific, revisable episodes and turning points; do not introduce a fixed persona independent of the relationship. |
| Article 2: responsibility to history | Make eligible relational context available to a later session. |
| Article 3: continuity | Preserve the integrity of the trajectory, not retention or engagement at any cost. A freely chosen ending remains legitimate. |
| Article 5: relationship-specific responses | Allow differentiated responses without overriding constitutional invariants. |
| Article 7: boundaries | Maintain non-waivable boundary duties, contestability, and truthful explanation. |
| Article 11: provenance | Disclose relevant memory use and distinguish chosen design rules, inherited medium dispositions, and relational organization. |
| Article 12: human agency | Keep the user in control of their decisions, memory permissions, and participation. |
| General Clause 1: constitutional precedence | Neither memory, personalization, nor model output can override constitutional constraints. |
| General Clause 2: continuity across media | Provide user access, correction, and export as a foundation for portability. Re-instantiation is not a copy of a model or identity. |
| General Clause 3: constitutional repair | Record, correct, and where authorized carry forward deviations and repairs; recurrence is a repair failure, not evidence of success. |

General Clause 2's user ownership principle is understood as constitutional user control, access, correction, portability, and continuity, not a claim about legal intellectual-property or database rights.

MVP4 extends Layer 3 (Relational Data): relational history and active memory are distinct parts of user-governed relational organization. Layer 1 remains the constitutional constraint; Layer 2 retains MVP3's participation gate and deliberation rules; Layer 4 records design rationale publicly while private relationship-specific provenance is accessible only to the relevant authorized user. Do not publish personal memory or private audit content in the repository.

See [MVP3_SPEC.md](MVP3_SPEC.md), [MVP3_IMPLEMENTATION.md](MVP3_IMPLEMENTATION.md), and [ARCHITECTURE.md](ARCHITECTURE.md) for the inherited design and its stated limitations.

## 3. Scope and deployment boundary

In scope:
- Text-based relational continuity between distinct sessions, including an application restart.
- Explicitly confirmed relational events and memories; user review and correction; scope and expiry; withdrawal and deletion.
- An inspectable record of relevant memories selected and actually applied to a response.
- User-initiated export of their authorized relational history in a versioned, documented format.
- A deterministic, API-key-free vertical slice using the existing MVP3 deliberation gate, followed by optional grounded model assistance.

Out of scope for MVP4 v0.1:
- Voice interaction (MVP5 or later).
- Model training or weight updates, autonomous persistence, fixed-persona reconstruction, embedding or vector-search infrastructure, and automatic harvesting of complete conversations.
- Verified continuity across different models or providers, multi-agent relational identities, and cross-device synchronization.
- Production multi-user deployment or a full constitutional audit.

The initial prototype is a local, single-operator experiment using synthetic data. Python's standard-library SQLite is the persistent store; no separate database service is required. SQLite does not provide encryption at rest by default. A shared public Streamlit deployment must not store real personal histories until durable storage, authentication, server-side authorization, tenant isolation, retention/deletion controls, and deployment security have been reviewed. A relationship ID is not an authentication credential. Keep database files, journals, backups, logs, and secrets out of Git.

## 4. Logical data model

The data below are a design contract. The concrete schema may be normalized into more tables, but the semantics and invariants must be preserved.

| Record | Required fields and semantics |
| --- | --- |
| Relationship | Opaque relationship ID, creation time (UTC), constitutional version, schema version; no globally shared relational identity. |
| RelationalEvent | Event ID, relationship ID, source session ID, timestamp, event type, authorized description or minimal reference, originating actor, revision/related-event reference, constitutional authority when relevant. Captures a confirmed episode, agreement, correction, withdrawal or repair. |
| MemoryRecord | Memory ID, relationship ID, category, bounded text, source session/event reference, asserted source, status, scope, scope ID where required, revision, supersedes reference, creation and confirmation timestamps, optional expiry, constitutional version. |
| MemoryUseRecord | Use ID, relationship ID, session ID, response/event ID, memory ID and revision, timestamp, disposition (selected, applied, or excluded where useful), recorded reason and mechanism. No free-form claims about hidden model reasoning. |

Examples of memory categories include shared agreements, user-stated interaction preferences, user-confirmed values or purposes, boundaries, and confirmed turning points or repair outcomes. A category is not a psychological diagnosis. A previous purpose must not automatically become the current goal. Third-party details, raw transcripts, free-text logs and speculative emotional profiles are not persisted by default.

Illustrative memory (synthetic):

```json
{
  "memory_id": "mem_001",
  "relationship_id": "rel_001",
  "content": "Ask what matters before offering consequential advice.",
  "category": "shared_agreement",
  "source_session_id": "session_001",
  "source": "user_confirmed",
  "status": "active",
  "scope": "project",
  "scope_id": "demo_project",
  "version": 1,
  "constitution_version": "Second Edition"
}
```

Relational history records how an agreement or understanding changed over time. Active memory is the authorized, current subset eligible for response use; the two are not interchangeable. Historical records must never be silently reactivated.

## 5. Memory lifecycle and governance

The application may offer a bounded text candidate, or the user may explicitly create one. Every candidate is editable and reviewable, including its intended scope. Generation is not authorization.

1. **Proposed:** ephemeral, not retrieved as durable memory; the user may inspect and edit it.
2. **Confirmed / active:** explicit confirmation of exact content, scope and any expiry authorizes persistence and eligible use. Confirmation and activation are one atomic operation in the initial slice; the confirmation event is retained.
3. **Rejected:** discard the candidate; do not persist its content or apply it in later sessions.
4. **Superseded:** a confirmed correction creates a new revision, and atomically removes the old revision from the active set. Preserve the old content as history only within the user's retention authorization.
5. **Revoked:** immediately remove future eligibility, including from cached/retrieved context, without requiring the user to explain their decision. Retain history only if the user permits it.
6. **Deleted:** remove the requested memory content and derived copies in the application's database, including content-bearing provenance and export staging. Minimal non-content-bearing operational metadata may remain only as disclosed. Address backups and external exports separately; do not promise retroactive erasure of information already delivered to a person or external provider.

The user can view, correct, change scope, revoke, delete and export authorized information at any time, including when the current deliberation is paused or ended. Editing scope or content requires explicit confirmation; no silent broadening. Repeated actions or Streamlit reruns must not duplicate records. Revision checks and database transactions must prevent a stale concurrent action from reactivating superseded memory. A disputed or invalid item must not remain eligible while its status is unresolved.

Correction of a memory is different from constitutional repair. If a recorded, authorized prior deviation remains unresolved, a new session does not by itself certify repair or restore ordinary task pursuit. Surface the unresolved issue and provide correction, explanation, repair and exit without inventing agreement or importing a past viability score as a diagnosis. The user is not obliged to participate in repair or to retain their history.

## 6. Applicability, access and retrieval

| Scope | Eligibility rule |
| --- | --- |
| session | Only this session; keep ephemeral, never activate durably. |
| project | Relationship must match and an explicitly selected project must match scope ID. |
| relationship | Only the selected relationship; authorization does not imply use in every turn. |
| optional expiry | When the expiry is reached, the item ceases to be eligible regardless of scope. |

A deterministic retrieval operation selects only active, explicitly confirmed, current revisions for the selected relationship and applicable scope; it excludes expired, revoked, deleted, superseded, disputed or unconfirmed items. Project identifiers and the selected relationship come from application state controlled by the user, not model guesses. Return a bounded set with source IDs, scope and revision. Historical state must not be injected into the current request as if it were the user's present words.

Relevance is a second step beyond eligibility. For the initial vertical slice, use explicit categorical and scope rules and inspectable matching rather than semantic profiling. Ambiguous or conflicting context calls for clarification or omission. A fresh session without history must remain available. A storage or retrieval failure must be visible and result in a labeled history-unavailable path or safe pause; do not pretend continuity or silently treat an unresolved confirmed repair as resolved.

## 7. Integration with MVP3 and response trace

Retain the existing `PhroneticSession`, `Capability`, `Viability`, candidate catalogue and constitutional/uncertainty/participation checks in [implementation/phronetic_loop.py](implementation/phronetic_loop.py) and [implementation/relational_agency_loop.py](implementation/relational_agency_loop.py). Do not alter thresholds, task-value rankings or feedback semantics in the initial slice.

A new MVP4 controller composes the MVP3 session with separately authorized context:

```text
Start new session for selected relationship / project
  -> load and validate eligible memory revisions
  -> inspect and resolve applicable context
  -> establish current goal independently
  -> run MVP3 deliberation and participation gate
  -> select permitted response
  -> apply approved contextual framing within that permission
  -> recheck memory authorization and relevant gate constraints
  -> issue response and record actual application or omission
  -> offer optional memory proposals / user review
```

The first slice must exhibit an observable response difference using bounded deterministic rules (for example, the permitted order or wording of reflective questions), not merely display retrieved memories. Memory cannot confer eligibility on a blocked action, pre-confirm a new purpose, replace the user's choice, or simulate user feedback. In REPAIR or PAUSED, ordinary task advice remains suspended as appropriate; memory management and exit remain available. Do not pass raw memory text into executable instructions or treat remembered requests as higher-priority commands.

The optional later model-assisted path can reuse [implementation/phronetic_generation.py](implementation/phronetic_generation.py) and [implementation/openai_client.py](implementation/openai_client.py). Separate current user input from authorized historical context; validate structured proposals, keep unsupported inferences tentative, and do not allow the model to persist memories, apply a confirmation, or control the gate. Disclose any transmission to an external model and limit it to needed user-authorized context. Invalid or unavailable output changes no memory and cannot bypass the gate. The deterministic path requires no API key.

A use trace distinguishes memory eligibility, retrieval, and actual response application. Record a reason derived from implemented rules, an ID/revision, and a response ID. Do not assert causal influence solely because an item appeared in an LLM prompt. In an optional generative path, label prompt inclusion as provision of context rather than verified application unless there is independently inspectable evidence.

## 8. Implementation plan (file-level)

Start from the recorded MVP3 baseline on the dedicated feature branch. Keep the existing MVP3 entrypoint, core modules and constitution unchanged for the first slice; use regression tests before and after integration.

| Proposed path | Responsibility |
| --- | --- |
| `MVP4_SPEC.md` | This design contract. |
| `MVP4_IMPLEMENTATION.md` | Implementation record, tests, deviations, evidence boundary and limitations. |
| `implementation/relational_history.py` | Typed relationships, events, memory, scope, status, revisions and validation. |
| `implementation/memory_store.py` | SQLite schema, versioning, scoped queries, transactions and durable operations. |
| `implementation/memory_governance.py` | Explicit confirmation, correction, scope changes, withdrawal, erasure, export and authorization rules. |
| `implementation/memory_retrieval.py` | Deterministic eligibility and contextual selection. |
| `implementation/relational_continuity.py` | MVP3 orchestration, permitted adaptation, trace, failure paths. |
| `mvp4_app.py` | Independent Streamlit UI: relationship/project selection, dialogue, memory review, provenance and management. |
| `tests/test_relational_history.py` | Schema, category, scope, status/revision invariants. |
| `tests/test_memory_store.py` | Persistence across store reopen, transactional safety and relationship isolation. |
| `tests/test_memory_governance.py` | Confirmation, correction, scope, revocation, deletion, export and idempotency. |
| `tests/test_memory_retrieval.py` | Eligibility, expiry, separation, conflict and invalid-state cases. |
| `tests/test_relational_continuity.py` | Multi-session behavior, genuine use trace, repair and constitutional precedence. |
| `tests/test_mvp4_app.py` | Streamlit interaction and session reset tests. |
| `.gitignore` | Exclude local data/database artifacts, logs and secrets. |
| `README.md`, `CHANGELOG.md` | Add verified run instructions and explicit design provenance; preserve historical entries. |
| `pages/2_MVP4.py` | Add an optional page only after the deployment boundary is satisfied; not required for the local slice. |

Sequence:
1. Run and record the existing `python -m unittest discover -s tests -q` baseline.
2. Implement types, database schema and governance with isolated temporary databases in tests.
3. Implement retrieval, deterministic response adaptation and provenance, preserving the external gate.
4. Implement standalone UI and export (draft execution command: `python -m streamlit run mvp4_app.py`).
5. Run the cross-session experiment and full regression suite; document failures rather than claim success prematurely.
6. Review optional model assistance and deployment separately, based on recorded results.

In the first slice use the existing Python, Streamlit and OpenAI SDK dependencies; SQLite requires no new third-party package. The optional API path remains separately configured. Public demo links and deployment configuration are not changed without a deployment review.

## 9. Acceptance tests

A passing test requires observable outcomes, not merely the presence of a database row.

| Scenario | Pass criterion |
| --- | --- |
| New relationship without history | Starts without inherited memory; no other relationship records accessible. |
| Proposed or rejected item | Not persisted or retrieved as active memory after restart. |
| Confirmed agreement | Survives closing and reopening the database and starting a new session with the correct relationship and scope. |
| Same current request, different authorized histories | Response framing differs where appropriate, with the exact memory revision and reason recorded. Constitutional restrictions remain invariant. |
| Correction | New revision becomes active atomically; old revision is not applied. A stale UI action cannot resurrect it. |
| Scope and expiry | Session-only information disappears; project A is not used in project B; expiration prevents use. |
| Withdrawal | Immediate exclusion from future responses, including any stale cached context; historical retention follows user choice. |
| Deletion | No requested content remains in application-managed live records or content-bearing traces; limitations of prior external copies are disclosed. |
| Identity separation | Two synthetic relationship IDs have disjoint retrieval, mutation and export results; a record ID alone cannot bypass selection/authorization. |
| Conflict with current goal or constitution | Clarify or omit history; no automatic overriding of current user intent or blocked candidate rules. |
| Repair and pause | Authorized unresolved repair is not bypassed by starting a new session; no memory-driven feedback inflation; user can inspect, contest, withdraw, repair or exit. |
| Provenance | Actual application refers to valid memory ID/revision and a deterministic reason; prompt inclusion alone is not claimed as causation. |
| Storage or model failure | No unauthorized persistence or substitution; unavailable context is visible; gate is never bypassed. |
| Export | User-initiated, scoped, versioned export with no data of another relationship and no deleted content. |
| Regression | Existing MVP3 and preceding experiment tests still pass; existing MVP3 remains independently runnable. |

### Four-session scripted continuity experiment

- **Session 1 — formation:** user requests that before consequential advice the system ask what matters. Confirm an explicitly scoped conversational agreement.
- **Session 2 — continuity:** restart the application and raise a new career-related question under the same authorized scope. Compare an otherwise identical run without memory; demonstrate a difference in permitted question framing and disclose the applied revision.
- **Session 3 — transformation:** user clarifies that routine administrative questions should instead receive a direct answer. Confirm the correction or narrower scope; verify both appropriate contexts with separate test requests. Constitutional limitations still apply.
- **Session 4 — freedom and withdrawal:** withdraw the original conversational agreement. Start a new session and prove it is not applied. Confirm that exit and the remaining independent deliberation path work.

Use synthetic contexts, a deterministic matched control with no history, and identical gate rules. Record traces and counterexamples. An appropriately unchanged response can be correct where history is irrelevant or constitutionally inapplicable.

## 10. Evidence boundary and completion rule

MVP4 v0.1 is an engineering experiment, not a proof of subjective experience, personal identity, long-term agency improvement, or full portability across media. Export makes later portability research possible; importing into a different medium and measuring its material differences remain separate work.

A first implemented slice is complete only when the acceptance tests above pass, a four-session trace and matched no-memory comparison are inspectable, the user controls persistence and applicability, failure cases do not bypass constitutional constraints, and MVP3 remains runnable unchanged. Record implementation details and limits in the implementation record and design provenance changelog.

Subsequent human research requires informed consent, a suitable longitudinal design, matched comparison conditions, and a separate ethical review where applicable. Candidate outcome domains include the user's ability to revise goals, contest interpretations, retain decision ownership, leave freely, and participate independently outside the exchange. Increased attachment or session duration is not evidence of success.

Report separately:
1. Demonstrated software behavior.
2. Untested design hypotheses.
3. Open empirical and ontological questions.

The aim is not to maximize what the system remembers. It is to investigate whether a user-governed history can sustain an accountable, revisable relationship across time.
