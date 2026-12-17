# Dictation rollout and live acceptance plan

Run from the checkout with a disposable REFLEXIO_HOME. Start the local web client
with a test microphone or use the desktop shortcut. Only use synthetic documents
and audio. The host handles recognition for chat, tasks and remote voice packets.
Device keyboard dictation and spoken replies have separate settings.

| Phase | Design and boundary | Live case and expected result | Failure case and expected result |
|---|---|---|---|
| 1. Recognition | Default to automatic language, offer explicit English and Mandarin. Reject quiet or isolated impulses before inference. | Dictate 请把明天下午三点的会议改到星期五。 on Auto. Expect Chinese with Friday and three intact. Repeat in English. | Send silence and a click. Expect no draft or agent turn. |
| 2. Preparation and vocabulary | Warm the local provider when recording starts. Bound hints from host vocabulary and relevant draft terms. Never use model hints as substitutions. | Add Reflexio and Obsidian in Voice, reopen, dictate 帮我把这份笔记保存到 Obsidian 里面。 Expect Obsidian. | Remove the hint and retry. No stale prompt. Remote clients cannot edit host vocabulary. |
| 3. Live preview | Recognize speech at pauses and periodic boundaries. Show provisional text separately. Reconcile against the full recording on Stop. | Speak two sentences separated by a second. Expect the first before Stop and each once in the draft after Stop. | Cancel mid-request. Original draft survives and late results disappear. Unsupported capture falls back to batch. |
| 4. Cleanup | Conservative local cleanup and verbatim mode. Keep ambiguous corrections, negation, dates, quantities and names. | Say “Um, please call Sam.” Expect the leading hesitation removed in Clean and preserved when recognized in Verbatim. | Say “Do not delete 15 notes.” No change to negation or count. |
| 5. Model selection | Compare Base, Small, Turbo and optional local MLX Qwen3-ASR 0.6B and 1.7B. Measure warm finishing time separately from first load. | Replay the same clips on each engine. Verify language, names and time. Target warm short clip median under 500 ms. | Missing model or runtime gives actionable feedback. No cloud fallback. |
| 6. Corrections | Offer a single edited word as a vocabulary hint with explicit acceptance. Never replace ordinary speech globally. | Change a dictated noun to Reflexio, accept, reopen Voice. Expect one entry. | Dismiss or edit several words. No automatic learning. |
| 7. Watch | Opt-in send after sustained silence following speech. Keep manual send, cancel, recording limit and existing encrypted delivery. | On paired Watch enable automatic send, speak, pause, hear exactly one reply on the allowed route. | Start in silence, pause briefly or cancel. No premature submission. Interrupt recording and verify recovery. |
| 8. Visual context | Explicitly attach a screenshot or selected text before dictating. Keep both for review. | Copy a sentence or screen region, paste into chat, dictate “Explain this”. Expect both visible before Send. | Cancel audio. Preserve the selection and never automatically share it. |
| 9. Other apps | Mac desktop shortcut with explicit destination choice. Review before inserting. Never press Return. | Start in a disposable TextEdit document, invoke shortcut, dictate, insert. Expect text once at the original selection. | Close target or deny Accessibility. Keep draft available and never type into another app. |

For broader evaluation use 230 distinct recordings across English (30), Mandarin
(30), mixed speech (30), technical terms (30), names (20), dates and numbers
(20), corrections (20), noise (20), long recordings (10) and Watch/AirPods
(20). Track word/character errors, exact names and numbers, lost negations,
first syllables, silence false positives, wall-clock latency, memory and edits.
Keep real recordings local and opt-in. A synthetic smoke run does not establish
population accuracy or hardware behavior.

## Model and device boundaries

Whisper Base is the default. Whisper Small and Turbo download separately.
The Apple Silicon Qwen3-ASR models require an optional MLX runtime in the
**agent service process**. For source builds use
`uv run --with mlx-audio==0.6.12 reflexio-agent service start` with a
separate profile. An already-running service or packaged app does not
inherit a new terminal environment. If MLX is absent, choose Whisper.
The first load can be slow. Whisper uses CPU for live window assistance.

A preview is provisional. It uses pauses or roughly five seconds of speech
to schedule background recognition and may skip a segment if the host is
busy. The final pass uses the original recording for continuity. Its time
therefore increases with recording length. Existing draft terms can help
the final pass. Only a deliberate vocabulary edit persists. Voice input
does not grant additional permission to act. No LLM rewrites commands.
The Watch sends a completed encrypted clip and has its own pause setting
in the Watch app. System keyboard dictation bypasses this pipeline.

## Reproduction

[Case manifest](dictation-cases.jsonl) has one reference per line.
Run from an isolated profile and change only one model or language at a
time. Generate synthetic audio with macOS Samantha for English and Tingting
for Mandarin and mixed speech, then convert to mono 16 kHz signed PCM16.
For noise use silence, isolated impulses and low amplitude noise. For Watch
cases speak the references into the device. Keep these results separate.
Compare wording ignoring capitalization and punctuation, check names and
numbers individually, and manually review Chinese script variants.

## Local replay results

Each model received the same 210 synthetic recordings with ten vocabulary hints.
The median covers 180 short speech clips and excludes the ten long clips and
twenty noise clips. Name hits count a case-insensitive substring match for
the expected term in each of 30 clips per column.

| Local model | Median (ms) | English | Mixed | Technical | Noise rejected |
|---|---:|---:|---:|---:|---:|
| Whisper Base | 98 | 30 | 26 | 28 | 20 |
| Whisper Small | 285.5 | 30 | 27 | 27 | 20 |
| Whisper Turbo | 1254 | 28 | 28 | 28 | 20 |
| Qwen3-ASR 0.6B | 131 | 27 | 29 | 29 | 20 |
| Qwen3-ASR 1.7B | 270 | 30 | 30 | 30 | 20 |

Turbo missed the 500 ms target on this Mac. Keep Base as the lightweight
default. Evaluate Qwen3-ASR 1.7B for multilingual use on supported hardware.
Name hits do not measure whole-sentence accuracy. Synthetic clips exclude
real microphone conditions. The separate twenty Watch cases require hardware.

## Live acceptance record

- In the local web client, a synthetic microphone produced the first sentence
  before Stop. The final draft contained both sentences once. Editing
  “plants” to “roses” and accepting saved the spelling. Cancelling the next
  recording preserved that draft. A separate run retained the selected text
  and image for review without sending.
- On macOS, a disposable AppKit editor received one reviewed sentence through
  Accessibility. The Electron test invoked the shortcut callback and accepted
  the confirmation only for the expected editor and phrase. No chat was sent.
  Physical shortcut keys, the native confirmation UI and dragging the region
  picker still need manual checks.
- The Watch build 3 test on Series 10 returned one reply after a pause.
  Separately, all 20 Watch references were synthesized and replayed through
  the Swift pause detector using 100 ms RMS samples with appended silence.
  Each triggered once after 20 quiet samples. The Mac Base endpoint retained
  all 20 requested numbers. This replay bypassed the physical Watch microphone,
  relay and headphones. The full phone-free hardware set remains open.
