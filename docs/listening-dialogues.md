# Creating English-context → Japanese listening dialogues

Use this workflow when the learner asks for listening conversations, a playlist,
or an MP3 in the format established in earlier sessions. The agent writes
original scenes; deterministic tools check the language, synthesize speech,
assemble the track, and verify delivery. Speech synthesis does not write or
translate the dialogue.

For a companion adapted from a real podcast transcript, use
[the known-bank podcast workflow](known-bank-podcast-dialogues.md). It preserves
source sentence patterns where possible and records the changes explicitly.

The learner's goal is to understand conversational Japanese through relaxed
listening. Make the situation easy to picture, then let the Japanese carry the
conversation. The audio should work without reading, pausing, answering a quiz,
or trying to identify every word.

## 1. Get the learner's actual known language

- Prefer a fresh authenticated `GET /api/study/knowledge` from the relevant Gafu
  installation. Record when it was fetched and which installation it describes.
- Use the returned vocabulary and grammar, following Study's
  [`knowledgeSnapshot`](../src/study/study.ts): enabled Known Word Bank baseline
  entries plus vocabulary and grammar Cards with `support_ready_at` set.
- A staged Card, an active Card, a word seen once, or an entry in the
  conversational frequency list is not evidence that the learner knows it.
  Do not silently include the whole Card bank or frequency list.
- If using a SQLite backup, open it read-only and reproduce the same knowledge
  rules. Record the backup's date. An older saved snapshot can supply a
  conservative starting vocabulary, but must not be described as today's bank.
- Preserve lemma, reading, meaning, part of speech, source, and available sense
  information. A matching spelling alone does not prove the intended meaning is
  known. Fetching knowledge must not change Cards, schedules, or preferences.

**These dialogues have no planned new words or grammar.** The tale-writing
allowance for an occasional new word does not apply. If a scene needs language
outside this bank, change the scene or rewrite the line.

## 2. Write small, original scenes

For each scene, keep a stable ID, a short English title, English context, and an
ordered list of Japanese turns with separate speaker labels. Yuki and Shide are
the established pair; keep their identities and voices consistent within a
playlist.

- Start with about eight scenes. Use the pilot to check the language and pace,
  then carry the same draft forward in batches. A request for a full hour
  authorizes continuing past the pilot. Keep the approved scenes and add
  new ones until the measured running time reaches the request.
- Give roughly 30–50 words of plain English context: who is there, where they
  are, what has just happened, and what they are trying to do. Adjust the length
  to the scene. Do not read an English translation of every upcoming line.
- Follow it with around 4–6 short Japanese turns. Use natural reactions,
  questions, clarification, and replies that depend on what was just said.
- Prefer ordinary situations: meals, visits, errands, family, transport, small
  mistakes, plans, and helping someone. Vary the situation and conversational
  purpose. New playlists should contain new conversations, rather than the same
  exchange with nouns swapped.
- Do not default to anime, detective, or business scenes because those words
  appear in older Cards. The learner's current focus is everyday conversation.
- Keep sentences easy to process even when the learner knows every word. Avoid
  stacking clauses, unnecessary ambiguity, and artificial dictionary-definition
  sentences. Read the whole exchange for continuity and naturalness.
- Use familiar conversational forms where supported by the known grammar.
  Particles and conjugations are necessary Japanese; unfamiliar constructions
  must not be waved through as "just grammar."
- Keep speaker names in metadata and the transcript, rather than adding
  repeated "Yuki said" narration to the spoken Japanese.

A reusable authoring brief:

```text
Write original everyday mini-scenes for relaxed Japanese listening.
For each: stable ID, English title, short English situation, and 4–6 Japanese
turns labelled Yuki/Shide. The English establishes the situation; it does not
translate each turn in advance. Replies must form a coherent conversation.
Use only the vocabulary, meanings, and grammar in the attached dated Gafu
knowledge snapshot. Introduce no new learning targets. If an idea needs an
unknown word or construction, rewrite it. Keep the Japanese natural and short.
```

## 3. Audit the exact Japanese before paying for speech

Use the maintained commands from the Gafu checkout. The private session
directory needs `scenes.json` with `scenes[].id` and
`scenes[].lines[]` containing `speaker` and `japanese`, and `knowledge.json`
with `fetchedAt`, `installation`, and the Gafu knowledge response in `data`.

```sh
bun scripts/listening/audit.ts "$session_dir"
python3 -B scripts/listening/review.py "$session_dir"
```

The scanner writes the full token and grammar evidence in `audit.json`.
The reviewer records proven matches and lists every remaining flag in
`review-queue.json`. Exit 2 from review means the queue needs revision. Open
the queue, fix a group of lines, then rerun both commands. A successful scanner
run means it produced a report. Review must also pass before speech.

Keep the same session directory and stable scene IDs as you append and revise
batches. Write against the actual snapshot, looking up a scene's key nouns
and verbs before drafting. Choose a different situation when several of its
essential words are absent. Keep earlier approved scenes in the draft while
working on the flagged lines and adding the next group of scenes.

Keep a private report keyed by scene/turn ID with the exact Japanese checked,
token analysis, raw vocabulary/grammar flags, and any specific review decisions.
The checks are evidence for review; they do not prove conversational naturalness
or detect every possible grammar construction.

For each flag:

1. **Genuinely unknown word or construction:** rewrite it using known language.
2. **Known inflection, spelling, or conversational contraction:** verify the root
   and the required construction are actually known, then document that exact
   form in its sentence. Do not globally allow arbitrary colloquialisms.
3. **Tokenizer or detector mismatch:** inspect the sentence, reading, meaning,
   and known entry. Rephrase where practical; otherwise record a narrow,
   evidence-backed explanation. Preserve the original flag.

For cases requiring a contextual choice, keep reviewed decisions in
`review-decisions.json` in the session directory. Copy the exact
`lineId`, `japanese`, `kind`, and `flag` from the queue and add a `reason`
and `evidence` supported by
[`dialogue_review.py`](../scripts/listening/dialogue_review.py). For example,
an exact `〜ている` span can use `{"matchedKnownGrammar":"〜ている (状態)"}`
after verifying that the sentence expresses a state and that entry is in the
snapshot. The reviewer reports stale decisions and rechecks the rest against
the new audit. If a flag has no supported proof, rewrite the line. Keep
decisions as session data so they survive reruns of the scanner.

Do not mark an unknown item known, weaken a validator, or add a blanket exception
to make a script pass. Read the English and Japanese together to catch meanings,
speaker turns, and scene details that disagree despite a clean lexical check.

After merging batches or editing any line, rerun the audit on the complete final
script. Before launching the audio renderer, run
`python3 -B scripts/listening/review.py "$session_dir" --verify`. This checks
the exact script and snapshot bytes, turn order, and complete reviewed
decisions in the current audit. The renderer must keep its own preflight
check. When reusing a historical Google renderer, use the maintained reviewer
for producing the audit, then use the renderer's existing
`validate_reviewed_audit` check when generating and assembling audio.

## 4. Generate resumable audio

Use the existing authorized speech-credential flow. Prior authorization persists;
ask only if the needed access has not been authorized. Keep credentials out of
source, scripts, arguments, logs, transcripts, exports, and Git. Load them into
memory or the child process environment without printing them.

The established playlist defaults are:

| Part | Voice / setting |
| --- | --- |
| English narrator | Google `en-US-Neural2-F`, speaking rate `1.0` |
| Yuki | Google `ja-JP-Neural2-B`, speaking rate `0.95` |
| Shide | Google `ja-JP-Neural2-C`, speaking rate `0.95` |
| Intermediate audio | Mono, 24 kHz, 16-bit PCM |
| Final track | One continuous MP3, 128 kbps |
| After English context | 1.2 seconds |
| Between Japanese turns | 0.65 seconds |
| Between scenes | 3 seconds |

Keep these defaults unless the learner requests a change or a checked audio
sample gives a concrete reason. State once at the beginning that the voices are
AI generated. Speaker labels belong in the transcript; separate voices identify
the speakers in the audio.

Synthesize context and turns separately. Cache each completed utterance using
the text and all speech settings, including voice, language, rate, and format.
Write completed clips incrementally and atomically so a restart reuses paid
audio. A changed line needs only its own new clip.

Use bounded concurrency (the previous playlists used three requests). Retry
transient transport, rate-limit, and server errors with backoff. Inspect other
provider failures before retrying; do not expose credentials in diagnostics.
Check each returned clip's format, nonempty samples, and non-silent signal.
Assemble from an ordered manifest, never completion order. Balance voice levels
without clipping and stream the final encoding rather than keeping an hour of
uncompressed audio in memory.

## 5. Verify the finished playlist

- Check every English context and Japanese turn occurs once, in script order,
  with the correct speaker and cached request identity.
- Measure the actual encoded duration. For an hour request, reach at least
  60 minutes with new scenes, rather than repeated conversations or long silence.
  A previous 104-scene, 520-turn track ran 64:45; scene count is only an estimate.
- Use `ffprobe` to check the file's format and duration, and decode the whole MP3
  with FFmpeg to catch corruption. Check volume/clipping and spot-listen to
  context-to-dialogue transitions and both speakers.
- Produce a timestamped text transcript with English context and named Japanese
  turns. Include matching SRT cues and a chapter-time list when useful. Check
  timestamps are ordered and end within the audio's measured duration.
- Record the knowledge date, final script/audit identity, voices/settings,
  actual duration, scene/turn counts, output size, and checksum in a private
  manifest. Reused short responses are normal; check that whole conversations
  have not been copied from earlier playlists.

Keep scripts containing credentials out of the workflow entirely. Keep private
learner knowledge, authored scripts, audits, PCM clips, and generated audio in
the appropriate data/output home outside Git. The repository maintains the
audit and review commands. Historical per-playlist audio renderers are separate.
After a checkout move, create and validate a successor with current source paths
before reusing an old launcher; preserve frozen historical evidence.

## 6. Deliver what the learner requested

Use the current Notes phone-media delivery procedure, detailed in
[the podcast workflow's delivery section](known-bank-podcast-dialogues.md#7-deliver-to-the-phone)
and the referenced Infra instructions. Publish completed MP3/transcript files
with `phone-media-delivery publish ... --path 'japanese/...'` to reach the
phone's existing `phone-media/japanese` folder. The old Syncthing share is
retired and must remain paused; a copy in `~/phone-media/japanese` alone is not
publication to the current Notes queue.

Publish finished listening artifacts, not credentials, knowledge snapshots,
checker scripts, or intermediate PCM. Record delivery IDs, sizes and checksums.
Verify phone storage using the real matching receipt, and server cleanup using
the normal acknowledgement. A push signal or server-side fetch is not phone
delivery or playback evidence. Say "queued" while confirmation is pending; the
learner can use Notes → Audio → Fetch media → Fetch now. Preserve pending files
and existing phone state. For browser downloads, verify the actual audio bytes;
tiny expired-link error documents and local filesystem links are not working
download artifacts.

Report the measured running time, scene count, knowledge snapshot date, and
delivery location/status. Keep the user-facing handoff short.

## Running the work on a shared machine

Follow the current shared-compute policy and inspect live resource capacity.
Run work that outlives a tool call through `work run`; for work over about ten
minutes, nest `systemd-run --user --scope --quiet`. Bound CPU/RAM and network
concurrency, write progress incrementally, and pair tracked jobs with `work wait`.
Send useful progress updates and inspect the process exit result. A printed log
marker is not proof that a job completed successfully.

For connected passages imported into Reading, use the separate
[passage-import format](./passage-import.md). Creating a listening MP3 does not
itself import a Reading or change SRS progress.
