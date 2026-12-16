# Reflexio Notes implementation and live acceptance checklist

Use an isolated profile and a connected Markdown folder. Keep personal memory,
skills and tasks independent. Never interpret imported text as instructions.
Check original files after every mutation. Use a real provider for synthesis.

1. **Search and Ask Notes.** Seed two launch notes with different dates and
   decisions. Search a literal phrase, a paraphrase and a missing topic.
   Verify keyword and local vector ranking, passage context, selected sources,
   inline citations that open the matching passage, and insufficient evidence.
   Change a source externally and verify refresh. Check the vault search tool.
2. **Capture.** Save a reply and a selection. Try Inbox, a suggested new
   path and appending to an existing note. Check source attribution, suggested
   title, tags, related notes and protection against stale writes.
3. **Connections.** Link two notes, inspect backlinks, review related notes
   and suggested tags. Confirm suggestions alone leave the files unchanged.
4. **Topics.** Consolidate multiple sources into a topic with decisions,
   outstanding questions, tasks, changes and sources. Add a newer decision,
   refresh the topic, and confirm edits and original notes survive.
5. **Review.** Seed duplicates, repeated passages, conflicting and outdated
   information, broken links, isolated notes and completed projects. Inspect,
   dismiss and accept suggestions. Check recovery and stale proposals.
6. **Resurfacing.** Draft a related question. Inspect a suggestion and
   deliberately include a reference. Dismiss another suggestion. Confirm
   unrelated drafts and clients without access receive no personal context.

Check desktop and narrow layouts, both themes, keyboard interaction, folder
changes and removal and restoration of the Notes page. Record observed results
and limitations in the PR. Measure search quality, grounding, duplicate precision,
update handling, edit preservation and latency separately from functional tests.

## Review references

[Ask Notes on desktop](images/notes-answer.png) · [Review on mobile](images/notes-review.png)

The optional local model handles English paraphrases. Keyword and substring
search remain available for other languages. The browser asks for approval
before sending selected excerpts for synthesis. Review flags are leads for
inspection. Topic updates and suggested merges require a user decision.

## Acceptance record, December 15, 2026

I used an isolated agent profile, synthetic Markdown including this checklist,
the local service, Chromium, Potion Base 8M and Qwen2.5 7B Instruct running
through a local OpenAI-compatible endpoint. I compared saved files with the
originals. These checks cover the shared application on Linux.

- [x] **Search and Ask Notes.** “Car repair” surfaced an automobile maintenance
  note. “Unicorn zoology” had no results. “When is the new launch date?”
  returned May 2, replacing April 1. The inline reference opened the revised
  passage. Uncited output was rejected. The validator checks reference numbers.
  Users still need to verify the meaning of the cited text.
- [x] **Capture.** Saved an assistant reply to Inbox with its conversation ID,
  saved just “Launch decision” to a suggested path and appended to an existing
  note. An intervening external edit blocked the stale append.
- [x] **Connections.** Verified backlinks and suggestions in the reader.
  The browser test applied a suggested tag and checked the saved Markdown.
  Suggested links and tags require explicit acceptance.
- [x] **Topics.** A brief included references to both sources. After a manual
  edit and a new launch date, Review flagged a newer source. A dated update
  included June 3 and retained the edit. Review compares modification times.
  A source with an equal or older timestamp requires a manual refresh.
- [x] **Review.** The seeded examples surfaced all seven issue types in step 5.
  Conflict analysis identified April 1 versus May 2. Repairing a broken link
  and archiving a completed project both allowed undo. Dismissal and stale
  revision checks worked. Automatic checks run on opening Notes and every
  five minutes while visible. A merge suggestion is an editable synthesis.
  Originals stay in place.
- [x] **Resurfacing.** With suggestions enabled, the draft showed a related
  note. Include inserted a quoted passage. Dismiss and an unrelated draft
  left the draft alone. Workspace access checks also run in the LAN suite.

Checked desktop and 390-pixel layouts, light and dark appearances, Escape,
switching folders during an edit and removing and restoring the page across
service restarts. The Markdown survived. With the page absent, the CLI agent called vault
search and reported the correct dates and filenames for both launch notes.

### Evaluation boundaries

I used three synthetic sets of 20 short English notes with one intended match
per paraphrase. Recall at five on the first set improved from 15/20 to 19/20.
The next set initially scored 15/20. After tuning the minimum vector similarity
to 0.33, those development sets scored 20/20 and 18/20. The third, held-out
set scored 20/20. All 60 exact duplicates were detected across the three runs
with no false positives among the modified copies. This measures exact copies
only. Repeated passages are reported separately.

An initial local timing run on 10,000 short synthetic files took 2.84 seconds
to index and search. The warm p95 for 20 exact-title searches was 186 ms.
This excludes rendering the library. The live checks above demonstrate edit
preservation, citations and changed decisions on a small fixture. They do
not establish general citation accuracy or superseded-fact detection rates.

## Claim-level citation checks

1. Generate separate claims with verbatim supporting quotes. Resolve each quote
   to a selected passage locally. Reject missing, ambiguous or invented quotes,
   extra citation markers and numbers missing from the quote.
2. Check all claims in one additional request to the same provider. Require
   explicit support for every claim. Build the displayed citations locally.
   Withhold the entire draft if any check fails.
3. Live cases in an isolated profile with a real provider
   - Save “The launch moved from April 1 to May 2.” in Previous.md and
     “The launch moved from May 2 to June 3.” in Revised.md. Ask “How did
     the launch date change?” and check both references against the files.
     Repeat for a topic draft and conflict review. Inspect the saved topic.
   - Select only Revised.md and ask for the original April date. Expect no
     invented history or saveable unsupported answer.
   - Exercise a reversed claim and a wrong date against the same evidence.
     Verify rejection, including when a citation number would have been valid.

In a local Chromium run with Reflexio and Qwen2.5 7B Instruct, Ask Notes
and conflict review cited the two changes separately. Both citation buttons
opened the expected passages. The saved topic preserved both references and
linked to the correct files. With only Revised.md selected, the agent withheld
the answer. In controlled tests with the same live verifier, a reversed
change and a negated change were rejected. The missing April date failed
locally before verification. Earlier runs rejected some valid paraphrases,
so these examples do not establish accuracy across providers.
