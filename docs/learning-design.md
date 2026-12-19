# Reflexio Agent learning design

**Decision.** Each capability owns retrieval, extraction and tuning. Retrieval selects existing candidates for the current use. Extraction asks what a new interaction teaches us. Tuning asks how well a particular saved revision served its purpose. Both use the same journal, model budget and component writers.

## Engineering principles

1. **Choose by responsibility.** A fact belongs in memory, a procedure requiring judgment in a skill, a callable operation in a tool, controlled execution in a workflow and delegated responsibility in a subagent. Tasks, notes and sessions keep their own records.
2. **Consolidate during extraction.** Look up relevant entries of the same kind before proposing a change. Prefer an existing identity. Let a workflow call a tool and a skill refer to it. Similar subject matter alone cannot justify deleting either.
3. **Tune one revision at a time.** Tie use to the exact content digest. Preserve name, kind, purpose and interface. Leave discovery, expansion and deduplication to extraction. Skip a revision with no new eligible evidence.
4. **Separate judgment from enforcement.** The extractor or tuner judges fit against evidence. Reuse integrity checks in the capability implementation. Require runtime permissions on every invocation. Learning conveys no additional authority.
5. **Prefer fewer changes.** A successful command can still give a wrong answer. Inactivity alone cannot justify removal. Preserve an earlier version for undo. Add another review or maintenance pass only for a demonstrated failure mode.
6. **Measure the outcome.** Track useful reuse, unsupported changes, regressions, reversals and calls per useful change. More files alone do not demonstrate improvement.

## Retrieval

Share ranking and budgets. Each kind determines which fields can match and what
the agent can see before use. A match never counts as a use or an authorization.

| Kind | Match on | Offer in chat |
| --- | --- | --- |
| Memory | Name, fact and surrounding context | Matching passages only |
| Skill | Name, description and procedure text | Description, then instructions on selection or read. Standing rules keep their own budget. |
| Tool | Operation name, public description and parameter names | Signature and description |
| Workflow | Name, declared purpose, instruction text or expected field names | Name and declared purpose |
| Subagent | Name and responsibility before the specialist memory section | Short role preview |

The catalog ranks each kind separately with the same local keyword and Unicode
search. Put explicit names first and interleave matches before applying a shared
cutoff. An empty group contributes nothing. Retain small inventories of procedures,
operations and roles so an agent can recognize an implicit need. Keep large ones
searchable on demand. Give knowledge and resources room under context pressure
and reuse spare capacity. No per-kind provider calls or persistent indexes are
required. Chat ranks every filename, then collapses duplicate facts before
the cutoff unless the user names them individually. Each preview fits on one line so an excerpt
stays with its identifier. Explicit search keeps all matching identities, with
separate rankings for rules and procedures. The existing optional query rewrite and embedding request cover
memories and skills together.

**Three consumers have different evidence needs.**

- Chat receives bounded previews and can ask for more through `search`,
  `search(kind="subagents", query=...)` and `list_tools`. Context diagnostics
  report the memory and resource identifiers that survived final prompt fitting.
- Extraction prioritizes matching full records for consolidation. Keep pending
  operations visible to extraction alone. Use structured identifiers directly,
  since a matching excerpt can itself contain a string like `memory/other:`.
- Tuning follows the use receipt to its exact kind, name and current digest.
  A similar result cannot stand in for an old revision. Manual memory correction
  retains its existing search exception.

## Data flow

~~~mermaid
flowchart TD
  J[Session journal] --> E[New interaction]
  J --> T[Use of an existing revision and later feedback]
  E --> G[Gate and retrieve same-kind examples]
  G --> X[Extract, consolidate and review]
  T --> D[Check eligibility and prior evaluation]
  D --> R[Evaluate one revision and propose a change]
  X --> V[Check citations, structure and current revision]
  R --> V
  V --> A[Apply with undo]
  V --> P[Keep unverified code inactive]
  V --> N[No change]
~~~

**Decision format.** An empty change list leaves state alone. A full body creates or updates an entry. A null body requests removal. Tuning cannot create entries. An update keeps the original identity. A removal changes active availability and preserves recoverable history. There is no periodic purge or cross-kind merge operation.

## Shared implementation

| Responsibility | Implementation |
| --- | --- |
| Orchestration | `core/engine.py` uses the existing after-reply worker or the synchronous CLI and shares the remaining request budget. |
| Retrieval | `context/` ranks candidates and fits context. `tools/reusable.py` supplies operation metadata. |
| Extraction | `conversation_learning.py` batches memory, skill and eligible role policies. `operation_learning.py` handles repeated sandbox operations and temporary tool retention. |
| Tuning | `tuning.py` selects revisions, narrows evidence, requests one decision per target and records how far each review got. |
| Evidence | Short labels such as `e1` resolve to journal IDs. Typed corrections count. Tagged attachment content is excluded. Tool results cannot authorize a personal fact. |
| Enforcement | Memory, skill, subagent and operation writers enforce local contracts. `verified_learning.py` compares replay output with results from the current turn. |
| Persistence | `components/__init__.py` checks content digests under the change lock. Manual imports stay proposals. History supports undo. |

Shared model calls are a cost optimization. A role review cannot veto a memory or skill. A specialist revision needs independent review during both extraction and tuning. Executables and roles retain extra evidence review because they can introduce runnable code or delegated instructions. There is no separate cross-kind consolidation pass, scheduled validator or second library.

## Evidence policy by kind

| Kind | Acquisition trigger | Tuning evidence |
| --- | --- | --- |
| Memory | Explicit durable fact or correction | Explicit read and later correction. Manual tuning can also select a matching saved fact. |
| Skill | Reusable procedure or standing instruction with quoted user support | Skill selection, read or supplied standing rule and later quoted feedback |
| Subagent | Useful assignment, named request or correction | Use of the named role at its current revision and later feedback |
| Tool | Successful repeated workspace or program operation | Named saved Bash invocation and later feedback |
| Workflow | At least two distinct repeated operations in order | Fresh use of a checked program and later feedback |

Use means the recorded operation was selected or invoked. A completed chat turn does not establish the tool's success. Only use receipts from completed turns qualify. An attempted call by itself cannot authorize a modification.

## Bounds and trade-offs

- At most six recent successful operations are matched against one earlier completed turn in the same chat. Keep normalized fingerprints in the journal and comparison outputs as transient digests. The model sees current examples and related entries. Ordinary chat history still contains user messages and tool results.
- The daily check is opportunistic. With host tool-management authority and budget, an eligible reply can trigger one target per chat per 24 hours. The check needs recent use and a subsequent feedback signal. No independent timer wakes a dormant chat. The same chat's manual `/tune` can inspect up to three targets. Both paths share the evidence cursor. A failed automatic attempt uses the daily allowance. A manual review can retry it without waiting. Queued jobs refresh review markers and keep their original evidence cutoff.
- Selection is bounded to recent evidence, with a 60-event and 24,000-character snapshot and a 16,000-character target limit. Each tuning request includes one target. A user correction can address more than one target. A change to the stored revision invalidates stale proposals. When tuning changes a memory, the resulting revision inherits the consumed feedback boundary. An invalid decision for one entry leaves the other decisions eligible.
- Automatic tuning requires learning provenance matching the current body. Edited files, restored versions and untracked imports do not qualify. Explicit extraction and manual commands have their own authorization rules. A direct edit changes the digest. Undo also preserves the existing conflict checks.
- New runnable entries have a narrow automatic path. Literal Bash commands must match a restricted read-only grammar and the observed script. Replay uses a disposable copy. Python steps must be restricted expressions, run without host calls, match the observed result of every step and satisfy their declared checks. These checks establish agreement on the observed case only. Other executable drafts and replacements require review.
- No cross-session evidence sweep, automatic merging of installed entries, or automatic deletion based on age. A future expansion should first demonstrate recurring failures on version-matched evaluation cases.

## Evaluation contract

Use disposable profiles, test the real CLI and inspect the journal and saved files. Test the original successful case again after each revision. Include a stale revision, a failed turn, a wrong citation, an unrelated capability with the same name, a bad workflow checkpoint, an edit during review and a repeated run with no new evidence. Keep controlled execution tests separate from live model quality observations.

Source paths are relative to `src/reflexio_agent/`. See `tests/test_capability_retrieval.py`, `tests/test_tuning.py`, `tests/test_learning_pipelines.py`, `tests/test_operation_learning.py` and `tests/test_specialists.py` for reproducible examples. See [the feature guide](https://github.com/ReflexioAI/reflexio-agent/blob/main/docs/learning.md) for commands and examples.

**Observed limitations.** In local trials a small model treated “Next time count JSON files instead” as a standing rule and omitted the tool use citation for a proposed revision. Reflexio kept the command unchanged. Explicitly naming the capability and correction reduces ambiguity. A reviewer also approved invented workflow checks. Replay caught the mismatch and kept that draft inactive. Keep these as separate classification, evidence and execution tests.
