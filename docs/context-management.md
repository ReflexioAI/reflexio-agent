# Working context • implementation plan and acceptance record

Scope is the shared agent loop on desktop, phone, web and CLI. Preserve the journal, permissions, live corrections and current task. The model decides when to look things up. No permanent working-memory store. Host diagnostics are optional. Use disposable profiles for validation. Merge only after live checks, review and CI.

| Phase | Required behavior | Acceptance evidence to collect |
| --- | --- | --- |
| 1 • Correctness | Unicode JSON, whole recent exchanges. Search current, other or all chats by subject with message provenance. Preserve exclusions, host switch and scoped permissions. | Compare short and long Chinese and English conversations, 100 turns including a first-turn decision, mixed topics, archive and deletion. |
| 2 • Budget | Resolve capacity by model with host override, account for images and reserve output. Use flexible targets of 15% instructions, 25% recent, 15% working state, 15% knowledge, 15% observations and 15% reserve. Never silently cut the request or rules. | Compare small and large budgets, oversized input and borrowing across categories. |
| 3 • Compaction | At 60% remove duplicates, 75% offload observations, 85% summarize older work beside verbatim recent turns, 95% tighten. Retry explicit context overflow once if smaller. Preserve objectives, corrections, decisions, progress, unresolved questions and references. Checkpoints must be rebuildable. | Repeat compaction, restart, test stale references, large documents and overflow. Never replay actions. |
| 4 • Efficiency | Stable prefix, deterministic discovery and deferred detail, bounded observations, paged result references, transient lifetime and cache usage where reported. | Compare prefixes, 50 observations, page an offloaded result, check expiry. |
| 5 • Personal context | Preserve chronological evidence and role boundaries, keep live Tasks and Notes authoritative, isolate subagents with scoped handoffs and reusable references. | Change a decision, verify live task and note reads, inspect isolated worker results. |
| 6 • Diagnostics | Optional breakdown by source, retrieval evidence, rule versions, compactions, offloads, estimated and actual usage, timing. Avoid recording raw context. | Inspect CLI output and journal, compare retrieval accuracy, omissions, unsupported answers and cost. |

## Live test protocol

1. Start a clean CLI profile and a real local model. Seed 100 completed exchanges beginning with “Japan trip hotel budget is $180.” Ask “What was my Japan trip hotel budget?” Expect $180 or a search that returns the original evidence. Repeat with a correction to $250 and a restart. Expect $250.
2. Mix a work subject with a Japan hotel preference in another session. Ask “Which hotel location did I prefer for my Japan trip?” Expect the preference without work details. Archive and delete the source, retry from fresh sessions and expect no matches.
3. Use equal-length English and Chinese messages. Ask “What is the marker?” Expect intact earlier context when capacity permits. Lower capacity and repeat with a large document. Expect a bounded request or a clear size error.
4. Ask “Read the large output and report the final marker.” Test a real sandbox command and range retrieval. Check the marker, receipt and expiry. Exercise 50 observations with a deterministic stress test.
5. Ask “What is the current task status?” and “Read the current travel note.” Check the current records after edits. Delegate a lookup and verify no parent history is handed to the worker implicitly.
6. Inspect the context report after the runs. Compare timing, source counts, estimates and provider counts when available. Exercise pressure thresholds and a rejected request with deterministic tests.

## Operating guide

The journal remains authoritative. The builder assembles each top-level chat and each delegated invocation independently. Older context is an extractive summary, so citations refer to actual journal messages. A restart rebuilds the summary from those messages. The builder never uses an earlier summary as evidence. Long statements can be omitted. Short questions and assistant reports retain their roles. An excerpt can be wrong or out of date. Confirm current status with Tasks or Notes.

The host can set these optional keys in `config.yaml` and restart the service.

```yaml
context_window: 8192
context_diagnostics: true
```

Use the **active serving limit**, which can be much smaller than the advertised model window. Remove the override to use family defaults. Reflexio budgets 128,000 for recognized official GPT families, 200,000 for recognized official Claude families, 8,192 for common local families and 32,768 otherwise. These are policy estimates, not discovered limits. The minimum override is 4,096. Input estimation allows roughly three ASCII characters per token, two tokens per common non-ASCII character and 2,048 per image. Real tokenization varies. Reserve 15% plus 256 tokens for framing and recovery. Chat completion limits on the OpenAI-compatible and Anthropic APIs use up to 2,500 of those output tokens. ChatGPT sign-in controls its own generation limit.

Mandatory instructions and the current request are charged first. The 15% instruction target can be exceeded. Other sections share remaining room by weight and lend unused space. Pressure compares estimated demand with usable input capacity. A compacted turn leaves source messages intact. Exact recent exchanges stay together. At high pressure the builder ranks earlier statements by correction, subject overlap, opening intent, authorship and recency, then presents selected excerpts in order. Current context is distinct from optional [chat search](chat.md#search). The model can call `search_chats(query, scope)` with `current`, `other` or `all`. The older chat search remains lexical. Embeddings continue to apply to the saved knowledge catalog when configured.

Compacted actions with their original arguments, large results and document sections (including text alongside images) are available through `read_result(ref, offset, limit)` in the original invocation only. Each action gets its own reference even when results are identical. Offsets count characters. The page defaults to 1,500 characters and is capped at 3,000. The references live in memory. They add no new permanent file and do not change existing receipt retention. Workers get explicit dependencies and fresh reference tables. Return source paths or message IDs to the caller, since a temporary reference cannot be used in another invocation.

Run `reflexio-agent context SESSION_ID` locally. Each JSON line is an event. Inspect `context` for estimated sections, pressure, ranked catalog names, checkpoint IDs, offloads, retries and elapsed time. Compare with `usage` and `cache_read` when the provider reports counts. Look at `rules_used` for revisions and chat search receipts for source IDs. Diagnostics are off by default. Enabling them records metadata in the local journal, including component names and message IDs, without copying raw prompts into the diagnostic records. Web clients receive redacted diagnostic entries. Disable logging by removing `context_diagnostics`. Existing receipts stay with their session.

## Acceptance review

These observations use disposable profiles, local Llama 3.2 via Ollama, the actual CLI, a loopback web service and Docker. The long chat was seeded with synthetic completed turns. Model answers can vary. The reproducible boundary tests are in [test_context_management.py](../tests/test_context_management.py).

| Phase | Implementation and evidence | Limits |
| --- | --- | --- |
| 1 | Both 2,200-character inputs preserved the earlier ORCHID marker. A fresh chat returned the five-minute train-station preference without the work topic. Archived and deleted sources returned zero matches. | The model sometimes skipped search or chose a narrow scope in earlier trials. The keyword search does not establish semantic equivalence. |
| 2 | The small and large window tests selected different amounts of history. An oversized plain request failed clearly before inference. Measured estimates of 5,969 and 5,935 versus provider prompt counts of 3,906 and 3,894 for the budget and correction. | Counts are estimates. Configure the actual deployed limit. Background learning, title generation and other specialized calls have separate policies. One repeated-character stress input produced the right chat reply but an invalid background extraction. |
| 3 | The first decision survived 100 exchanges. A repeat initially surfaced the old budget after correction. Showing the latest matching user statement beside the checkpoint yielded $180 then $250 across separate CLI runs. A local gateway injected a context rejection. The retry reduced serialized messages from 18,550 to 12,380 characters and Ollama answered $180. A stricter gateway rejected both and the CLI stopped with guidance. | The summary selects quotes and preserves roles. It cannot guarantee every older decision or resolve ambiguous contradictions. The gateway tested failure handling without requiring a hosted provider. |
| 4 | A real sandbox sequence returned 1,750 as its last line through a preview. A 500-character file page supplied CEDAR. Tests exercised 50 observations, duplicate removal, one execution per action, reference expiry and stable system instructions. | Earlier runs included a malformed command and an incorrect tool choice. The stress test uses generated observations. Cache savings depend on provider behavior. |
| 5 | After edits, the web chat saw the completed hotel task and Osaka in Travel.md. An instrumented loopback gateway saw the private marker only on parent requests and the worker returned Paris. Oversized dependency results were recoverable in the assigned worker in tests. | In exploratory runs the model inferred an unsupported locked state or tried an unnecessary app lookup. A blocked lookup opened no app. The scoped status and destination checks subsequently passed. |
| 6 | Local context output listed 56 then 57 compacted turns and 11 source IDs each. Model request plus assembly took about 6.3 and 5.2 seconds respectively. No raw chat or work text appeared in the diagnostic output. | These timings are examples from one machine, not comparative benchmarks. The report explains inclusion through categories, order and source IDs. It cannot explain private model reasoning. |
