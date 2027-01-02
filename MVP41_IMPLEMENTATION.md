# MVP4.1 implementation record

## First synthetic slice — 2 January 2027

Baseline: `36f7d59a7e30d022bf0d91f377a5f5396b72b790`. Python 3.12,
Streamlit 1.36.0, OpenAI SDK 2.54.0, no API key. Baseline: 122 tests passed.
With the new startup and dialogue/repair tests: 124 tests passed.

```bash
MVP41_LOCAL_SYNTHETIC=1 python -m streamlit run mvp41_app.py --server.address 127.0.0.1
```

Use fictional inputs. Each browser session owns a temporary SQLite store, reused
across logical dialogue sessions in that browser session. Confirmed agreements
can frame later responses through the MVP4 controller. The dialogue stays in
browser-session state on the server. A new logical session opens a fresh
MVP3 session and carries unresolved repair within the browser session.

This slice treats each input as the current request and uses deterministic MVP4
responses. Model generation, durable history across application restarts,
real-data authentication and storage, and ChatGPT import are pending.

## Second synthetic slice — gated model wording

Set `MVP41_ENABLE_LLM=1`, `OPENAI_API_KEY`, and optionally `OPENAI_MODEL`
before launching the same localhost command. Then enable model sending in the
UI. Use synthetic inputs. The default remains local deterministic wording.

Only the gate-selected clarification or options framing may be rendered by
the model. The model sees the current synthetic turn plus up to six recent
eligible model exchanges. Local memory context and the local repair exchange
are excluded. Generation uses a structured envelope and a local fallback on
unavailable or invalid output. Structural validation cannot establish that
every wording choice is free of steering. Repair, pause, exit, and governance
remain in local code.

128 tests passed on Streamlit 1.36.0 and OpenAI SDK 2.54.0. The new tests use
synthetic inputs and a simulated Responses API, including the chat entry point,
opt-in, context carryover, invalid action, and no generation during repair.
Live API verification awaits a configured key in the user's local environment.

## Durable synthetic memory

The localhost app stores its synthetic relationship at
`~/.relational-ai-mvp41-synthetic/history.sqlite3` (under the Windows user home
folder on Windows). The existing synthetic-mode guard still applies.
This dedicated SQLite database holds explicitly confirmed memory, its
governance history, and memory-use traces. Chat turns and the API attempt
counter live in browser-session state. The app opens the same database on
restart. Retained withdrawals remain ineligible.

The earlier temporary browser store has no migration path. SQLite storage
in this slice remains for synthetic data. It is not encrypted by the app.

## Synthetic ChatGPT import preview

The localhost screen includes two fixed, fictional excerpts and their proposed
memories. Each form shows the source reference, exact memory, category, scope,
and expiry policy. An item is saved only when its own confirmation checkbox and
import button are submitted together. The SQLite transaction saves the approved
memory and source reference through existing governance; it does not copy the
excerpt. Repeating the same approval is idempotent. A withdrawn, deleted, or
revised item cannot be overwritten or reactivated by replay. No real ChatGPT
export, upload, or live account access is used.

The UI test verifies preview, individual approval, provenance, deduplication,
and rejection of replay after withdrawal. The full local suite passed 130 tests.

## Local synthetic JSON and editable preview

The import screen offers the fixed examples and **Local synthetic JSON**.
For a local file, select the source reference, edit the memory text, scope and
optional expiry, then choose **Preview edited memory**. **Approve and import
preview** saves the displayed version. To change that version before approving,
edit the fields and generate the preview again. For project scope, enter the
same project ID when starting a dialogue. An expiry date represents midnight
UTC at the start of that date.

Example UTF-8 file `synthetic-excerpts.json`:

```json
{
  "format": "mvp41-synthetic-v1",
  "synthetic": true,
  "items": [
    {
      "reference": "lighthouse-01",
      "excerpt": "Fictional user: Please ask for my initial judgment before discussing options.",
      "memory": "Ask for my own initial judgment before exploring options.",
      "category": "shared_agreement"
    }
  ]
}
```

Files are limited to 64 KiB and 20 items. References must be unique in the file
and stable across imports. File references have a separate namespace from the
fixed examples. Supported categories are `shared_agreement`,
`interaction_preference`, and `turning_point`. The file and raw excerpts stay
in local application memory. The synthetic flag declares intent and does not
verify that the text is fictional. Use only invented data.

The full suite passed 132 tests. The file workflow test supplies a synthetic
file through the upload widget boundary, checks edited content, project and
expiry, and verifies response behavior both inside and outside the project.

## Transfer approved synthetic memory between local environments

In **Transfer approved synthetic memory**, download the current JSON from the
source. On the destination, load it under **Synthetic memory transfer**.
Review each candidate's content, source reference and revision, category,
scope, and UTC expiry. **Approve transferred memory** creates a fresh local
confirmation while preserving the memory ID, source reference, scope and expiry.
Expired candidates cannot be approved. The transfer JSON is plaintext and is
for synthetic data. No dialogue transcript or API credentials are included.

Current exports include only active unexpired memory and content-free IDs for
withdrawn or deleted items. In the destination, **Apply transferred withdrawals**
records those IDs, withdraws any existing active matching copies, and prevents
older exports from recreating those IDs, including after restart. This action
does not erase previously retained destination history. Ordinary deletion
remains available in memory management. Offline stores learn about later
withdrawals only after the new withdrawal IDs are applied.

135 tests passed, including cross-store review and approval, provenance and
expiry preservation, and replay after withdrawal in both fresh and existing
destinations.

## Encrypted synthetic transfer

Update the local environment with `python -m pip install -r requirements.txt`.
In **Transfer approved synthetic memory**, enter a strong, unique passphrase,
click **Prepare encrypted export**, then download the `.mvp41` file. Prepare a
fresh export after changing or withdrawing a memory. On the destination, load
the file, enter the same passphrase and click **Decrypt transfer**. Review and
approve each candidate individually. Apply transferred withdrawals separately.

Version 1 uses AES-256-GCM from the cryptography package, with a random 96-bit
nonce and a key derived using PBKDF2-HMAC-SHA256 (600,000 iterations and a random
128-bit salt). The file header is authenticated. An incorrect passphrase,
damaged file, or legacy plaintext transfer cannot open an approval screen.
The SQLite database is outside this file encryption and remains synthetic-only.
Offline destinations enforce withdrawals after the encrypted update is decrypted
and its withdrawal IDs are applied.

The synthetic suite passed 136 tests, including wrong-passphrase rejection in
the app, altered and truncated ciphertext rejection, cross-store approval, and
blocking older encrypted exports after a transferred withdrawal.

## Encrypted local synthetic memory

On startup, enter a storage passphrase in **Unlock synthetic memory**. The
first unlock initializes `~/.relational-ai-mvp41-synthetic/encrypted-history.sqlite3`.
Later browser sessions and process restarts require the same passphrase. A
wrong passphrase leaves the workspace locked. The passphrase is independent
of the one used for transfer files.

SQLite stores authenticated ciphertext for memory text, including superseded
revisions and redaction placeholders. The key is derived from a random
per-store salt, and each encrypted value has a fresh nonce and is bound to
its relationship, memory ID and revision. The derived key stays in the
unlocked application session. IDs, event metadata, scope, timestamps, and
withdrawal markers remain readable in SQLite. There is no plaintext history
download in MVP4.1; use the encrypted transfer workflow.

The legacy `history.sqlite3` is not read or changed by the new app. To carry
forward synthetic memory from that file, use the preceding version
(`290bf2b`) to prepare an encrypted transfer, including withdrawal markers,
then apply those markers and reapprove the desired items in the encrypted
workspace. Old plaintext files and backups are not erased by this process.

137 tests passed. Coverage includes the UI refusing a wrong storage
passphrase, the correct passphrase restoring usage in a new app session,
verification of ciphertext in SQLite, encrypted revision redaction, and
a stale import blocked after withdrawal and reopening the encrypted store.

## Encrypted SQLite image (metadata included)

The new workspace uses `~/.relational-ai-mvp41-synthetic/sealed-history.sqlite3`.
The local SQLite file contains an authenticated encrypted database image and a
key-derivation salt. The application opens the image in RAM, where existing
memory, scope, expiry and withdrawal rules run unchanged. Writes replace the
encrypted image in a SQLite transaction. Source references, project IDs,
expiry timestamps, governance events and withdrawal IDs are inside the image.
The outer file format and approximate data size are visible.

The preceding `encrypted-history.sqlite3` is a separate workspace whose metadata
remains readable. To move its synthetic records, use version `7e8268d` to
prepare an encrypted transfer, then unlock the new workspace, apply the
transferred withdrawals and reapprove the desired records. The older store
and any backups are not modified. Previously retained history is not part of
that transfer.

138 tests passed. A reopened image preserves scope and expiry, including
exclusion at the exact expiry time. The test inspects the on-disk container
for the absence of synthetic metadata and verifies that a stale import stays
blocked after applying a withdrawal and reopening the database. This feature
is for synthetic data only.

## Read-only migration of legacy synthetic SQLite

Unlock a fresh sealed workspace and expand **Migrate a legacy synthetic SQLite
workspace** if a legacy file is present in the same application directory.
Select `encrypted-history.sqlite3` (enter its legacy storage passphrase) or
`history.sqlite3` (leave the legacy passphrase blank). Confirm that the source
contains only synthetic data and click **Migrate legacy workspace**.

Migration supports the previous MVP4.1 schema version 2 workspaces. It copies
one complete relationship, including revisions, original source references,
scope, expiry, governance events, use references and withdrawal/deletion
state. The old file is opened read-only. The destination must be empty apart
from its initial relationship and can be migrated once; there is no merge
into existing destination history. The copy is committed as one encrypted
transaction. If a passphrase, validation or final commit fails, the original
file is preserved and an empty destination can be retried. Any legacy files
remain on disk under the user's control.

141 tests passed, including explicit UI confirmation, preservation of source,
scope, expiry and both withdrawal forms, and a simulated failure sealing the
destination that leaves both database files unchanged before retry.

## Verify and delete the legacy file

Close the old application. In the new app, open **Verify and delete a migrated
legacy SQLite file**, select the source, and click **Compare legacy and sealed
workspaces**. Supply the legacy passphrase for a source encrypted by the older
version. The comparison shows row totals and exact-match results for the
relationship, memory revisions (including provenance, scope and expiry),
events, use records, and deletion markers. Equal totals alone do not pass.

After a match, explicitly authorize permanent deletion, supply the legacy
passphrase again if needed, and choose **Delete verified legacy file**. The app
reopens and compares both stores again and checks the identity and fingerprint
of the selected file. It refuses deletion with a mismatch, absent authorization,
an invalid passphrase, or active SQLite sidecar files. Only the selected legacy
SQLite file in the workspace directory is deleted. Copies and backup files are
outside this action, and file deletion does not promise forensic erasure.

142 tests passed. Synthetic UI tests verify retention before approval and
deletion after approval; a changed scope with equal row counts blocks deletion
even after a previously successful comparison.

## Encrypted workspace backup and restore

Open **Back up and restore synthetic workspace**, enter a backup passphrase,
and prepare and download the `.mvp41backup` file. It contains the complete
SQLite image at the time of backup, including revisions, provenance and
withdrawal/deletion state. It uses authenticated encryption and a separate
passphrase from storage. The backup is subject to the 1 MiB image limit of
the shared encryption envelope.

On the destination, unlock or create a synthetic workspace. If a newer
withdrawal/deletion transfer exists, apply it in **Transfer approved synthetic
memory** before restoring. Then inspect the backup with its passphrase, verify
the counts, confirm that later withdrawal information was reviewed and applied,
and click **Restore reviewed backup**.

Restore accepts a destination with no existing memory, events, or use records.
It preserves destination deletion/withdrawal markers and excludes their
associated backup revisions, events and uses. Existing history blocks the
operation. Validation, copying and persistence leave the destination unchanged
if restore fails. A new offline destination cannot discover withdrawals made
after the backup unless it receives a newer update. Keep the latest encrypted
withdrawal transfer separately from older backups.

145 tests passed with synthetic data, including incorrect passphrases and
tampering, preservation of existing history, rollback after a simulated seal
failure, and filtering older backup records after applying newer withdrawals.

## Required separate withdrawal file for restore

In **Back up and restore synthetic workspace**, use **Prepare encrypted
withdrawal file** and download the `.mvp41withdrawals` file from the backup
source. The authenticated file carries workspace identity and withdrawal/deletion
IDs, with no memory text or transcript. Generate a new one after withdrawals
and keep the latest copy separately from older backups. A zero-ID file is
valid and is required even when there are no withdrawals.

On the destination, inspect the backup, select its latest withdrawal file,
and choose **Verify and apply withdrawal file** with that file's passphrase.
Only then is **Restore reviewed backup** enabled. The app checks that the
workspace matches and that the file includes every withdrawal already recorded
in the backup. A nonempty destination is rejected before applying markers.
The restore transaction checks that the IDs are present and excludes matching
older memory records, related events and use traces.

An offline restore cannot determine whether a newer withdrawal file exists
elsewhere. Use the most recent authenticated file from the source.

146 tests passed. Coverage includes missing, damaged, unrelated and incomplete
withdrawal files, a wrong passphrase in the UI, an explicitly empty file,
older backup filtering, and rollback with a simulated commit failure.

## Versioned withdrawal files

Withdrawal files now carry a UTC issue time and an increasing version for
their source workspace. Issuance and application record the version inside the
sealed database. A destination rejects a version lower than the one it has
recorded, or a file with the same version but different authenticated contents.
Reapplying the identical version is allowed. Restore also checks the version
recorded in the backup itself, and rechecks the destination version in the
restore transaction.

Re-export unversioned withdrawal files with the updated source app. Older
workspace backups can still be inspected and restored with a matching
versioned withdrawal file. The screen displays the applied version and issue
time and explicitly states that the latest version across offline devices is
unknown. Timestamps are informative and do not override version ordering.

147 tests passed with synthetic data, including rejection of an older version
after reopening the destination, rejection of a conflicting same-version
file, and non-restoration of a deleted memory from an older backup.

## Dated and versioned workspace backups

Each backup now carries an authenticated UTC creation time and a per-workspace
version number. The restore view shows the backup and withdrawal version
numbers and timestamps together and reports whether they name the same
workspace and whether the withdrawal file was issued at or after backup
creation. The version sequences are separate counters. Their numbers are
displayed for identification, while timestamp ordering is used across file
types. Both conditions are checked again when applying and restoring.

Create the backup first, then issue its withdrawal file from the same source.
A legacy backup with no authenticated creation time can be inspected, but
restore stops because ordering cannot be verified. Re-export both files from
the source when available. Offline timestamp comparison cannot establish that
a selected withdrawal file is the latest one available.

149 tests passed using synthetic data, including backup version persistence
across reopening, the timestamp and workspace mismatch screens, and rejection
of a legacy backup missing creation time.

## Bind withdrawals to one backup

New backups carry an authenticated random backup ID. To issue a withdrawal
file, select the intended backup under **Target backup for withdrawal export**,
enter its backup passphrase and the new withdrawal-file passphrase, and prepare
the file. The source app verifies the selected backup belongs to its workspace
and places that backup's ID in the authenticated withdrawal file.

At restore, the comparison table displays both backup IDs as well as versions
and UTC times. A different ID blocks applying or restoring, even when both
backups came from the same workspace and the withdrawal file was issued later
than either backup. To issue later withdrawals for an older backup, select
that same backup again on the source. Workspace, issue time and recorded
withdrawal-version checks still apply. Re-export older file formats that lack
backup IDs.

150 tests passed using fictional data, including a later withdrawal file
that is accepted for its original backup, rejected for a second backup from
the same workspace, and suppresses a deleted memory when restoring.

## Download a backup with its first withdrawal file

Enter a backup passphrase and an initial withdrawal file passphrase under
**Back up and restore synthetic workspace**. Choose **Prepare backup and
initial withdrawal file**, then **Download backup and withdrawal ZIP**.
The archive holds the individually encrypted `.mvp41backup` and
`.mvp41withdrawals` files with the same authenticated backup ID. The backup
and the initial list are captured in one transaction, including a valid
empty list when no IDs have been withdrawn. A preparation failure rolls back
both version counters.

Extract the two files before loading them into the existing restore flow.
To issue a later withdrawal file, select the original backup under **Target
backup for withdrawal export** and use **Prepare encrypted withdrawal file**.
This produces a new withdrawal file only, for the same backup ID. Keep the
latest withdrawal file for that backup.

152 tests passed using synthetic data, including the paired export screen,
matching IDs, standalone later issuance and restore, and rollback of a
failed pair preparation.

## Restore directly from the paired ZIP

Select the ZIP under **Encrypted workspace backup or ZIP** and provide both
the backup and the bundled withdrawal passphrases. **Inspect workspace backup**
reads the two expected archive members in memory without extracting files.
The app authenticates both encrypted files and checks the workspace, backup ID,
and withdrawal version and time before showing the restore actions. Missing,
duplicate, extra, damaged, or mismatched members block that workflow.
The ZIP format produced by the app uses two stored members.

Choose **Apply bundled withdrawal file**, or select a later encrypted
withdrawal file and choose **Verify and apply withdrawal file**. A later file
must target the same backup, have a higher withdrawal version, and contain
the bundled withdrawals. After applying either valid file, choose **Restore
reviewed backup**. An invalid bundled file cannot be bypassed with a separate
withdrawal file. The individual-file restore workflow remains available.

154 tests passed using synthetic data. The UI test checks missing, modified
and mismatched ZIP members and a direct ZIP restore with a later withdrawal
file. A separate test restores the verified bundle using only its initial
withdrawal file.

## Issue later withdrawals directly from the original ZIP

Under **Target backup or ZIP for withdrawal export**, select the original ZIP.
Provide the backup passphrase and bundled withdrawal passphrase for the ZIP,
plus the passphrase for the new withdrawal file. **Prepare encrypted withdrawal
file** authenticates both ZIP members, checks their workspace and backup IDs,
and issues a separate checkpoint for the same backup. Missing, modified, or
mismatched members block issuance. The new version must follow the bundled
version and preserve its withdrawal IDs. A standalone encrypted backup can
still be selected instead.

At restore, select the original ZIP and authenticate its two members. Then
load the newly issued file under **Later encrypted withdrawal file (optional)**
and verify and apply it before restoring.

155 tests passed using synthetic data, including rejection of bad ZIP members
before issuing a withdrawal, and issuance and restore against the same original ZIP.

## Replace withdrawals in an existing ZIP

Open **Update the withdrawal file inside a backup ZIP**. Select the existing
ZIP and a newer standalone withdrawal file for the same backup. Enter the
backup passphrase, current bundled withdrawal passphrase, and newer file's
passphrase. **Prepare updated ZIP** authenticates all three files and checks
workspace, backup ID, version, issue time and cumulative withdrawal IDs. An
equal or lower withdrawal version and a file for another backup are rejected.

**Download updated ZIP** saves a new ZIP. Its backup member is byte-for-byte
identical to the original encrypted backup. Its withdrawal member is the
newer encrypted file as supplied. The originals are not edited. To restore,
select the updated ZIP and use the original backup passphrase and the newer
withdrawal file's passphrase. Apply its bundled withdrawals and restore; a
separate withdrawal upload is unnecessary for that version.

156 tests passed using synthetic data, including ID mismatch, same-version
and downgrade rejection, byte-for-byte preservation of the encrypted backup,
and restore from the updated ZIP alone with a deleted memory excluded.

## Refresh a ZIP from the current workspace

In **Update the withdrawal file inside a backup ZIP**, keep **Withdrawal update
source** set to **Current workspace**. Select the original ZIP and enter its
two existing passphrases. **Prepare updated ZIP** authenticates the original
pair, checks that it comes from the current workspace, and issues a newer
withdrawal file from the workspace's current withdrawal and deletion IDs.
It copies the encrypted backup byte-for-byte into the new ZIP, keeping its ID.
The new withdrawal file uses the original bundled withdrawal passphrase.
**Download updated ZIP** saves the pair; no intermediate download or upload
of a standalone withdrawal file is required.

The original ZIP is never rewritten. Wrong passphrases, missing, modified or
mismatched members, or a workspace missing withdrawals already present
in the original ZIP block the operation. The new version is recorded only
when the refreshed ZIP has been prepared successfully. The **Existing
withdrawal file** option still supports replacing the bundled file manually.

157 tests passed using synthetic data. The direct-refresh UI test verifies
rejection of invalid ZIPs without changing stored version state, identical
backup bytes and ID, and restore from the refreshed ZIP alone.

## Review ZIP withdrawal changes before authorizing

Choose **Preview ZIP update** after selecting the ZIP and entering the
passphrases. Both update sources show the backup ID, current withdrawal version,
planned version, and the exact additional withdrawal/deletion IDs. A preview
does not issue a version or create a ZIP. If there are no new IDs, the version
is unchanged and no approval action is offered.

For a nonempty change, re-enter the passphrases and select **Approve and prepare
updated ZIP**. The app revalidates the inputs and compares the approved list
and version with the current state in the issuance transaction. If the list
or planned version has changed, preview again before approving. Existing backup
bytes are preserved and the previous ZIP remains available.

158 synthetic tests passed, including preview without issuance, explicit
approval in both update paths, and unchanged stored state after a no-op
or a stale approval.

## Approved ZIP update history

**ZIP update history** lists each successfully prepared, approved ZIP update
with its backup ID, UTC update time, previous and new withdrawal versions, and
added withdrawal or deletion IDs. It records preparation of the new ZIP, not
whether a browser downloaded the file. Both the current-workspace update and
standalone withdrawal replacement use this history.

The history is inside the authenticated encrypted SQLite image. For a current
workspace update, issuing the withdrawal version and writing the history entry
commit together. The app returns the ZIP only after the history entry commits.
Preview, no-op, failed validation, and unapproved updates do not add entries.
Workspace backups include history already recorded when the backup is created.

158 synthetic tests passed. The UI tests check both update paths, confirm an
unapproved preview leaves no history, and reopen the workspace to verify the
same history fields are displayed. The no-change test also checks that the
history stays empty.

## Windows account confirmation and session lock

Install the updated requirements before launching. This slice is for a
single user at an interactive Windows desktop. **Unlock synthetic memory**
opens the Windows credential dialog. Enter the Windows account password
there, and use the separate storage passphrase in the app. Windows verifies
the password and the app compares the validated token SID with the SID of
the Windows account running the server. The first successful unlock binds
the sealed workspace to that SID. On restore to a different local installation,
the destination keeps its own account binding. The Windows password is
not sent through the browser or stored by the app. This slice uses account
password confirmation; Windows Hello PIN and biometrics are outside it.

**Lock workspace** clears the decrypted session state and requires Windows
confirmation plus the storage passphrase again. An idle browser session locks
after 15 minutes of no app activity. The active session checks the deadline
every five seconds, and each full app run checks it before processing user
actions. Closing and reopening in a new browser session requires a new
unlock. Locking does not delete the sealed workspace or previously saved
downloads.

The test environment verifies app-level denial, owner SID mismatch, manual
lock, timeouts and renewed authentication with an injected Windows boundary.
The native Windows dialog, account provider compatibility and the live timer
in an interactive Windows browser still need a synthetic Windows smoke test.
With real history still out of scope, per-operation reauthentication and
operational checks are separate work before enabling it.
