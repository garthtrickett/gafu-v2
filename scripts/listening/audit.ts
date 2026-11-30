import { createHash } from "node:crypto";
import { chmod, mkdtemp, readFile, rename, rm, writeFile } from "node:fs/promises";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import {
  classifyKnownVocabulary,
  type KnownVocabularyEntry,
} from "../../src/analysis/known-vocabulary.ts";
import { createKuromojiAnalyzer } from "../../src/analysis/kuromoji-analyzer.ts";
import { loadKuromojiFromDirectory } from "../../src/analysis/loaders.ts";
import { normalizeJapanese } from "../../src/analysis/normalization.ts";
import { declaredGrammarDetector } from "../../src/learning-material/declared-grammar.ts";
import { parseBroadPartOfSpeech } from "../../src/learning-material/generated-decode.ts";
import { normalizeReading } from "../../src/learning-material/validator.ts";
import type { KnowledgeSnapshot } from "../../src/study/contracts.ts";

type Turn = { speaker: string; japanese: string };
type Scene = { id: string; lines: Turn[] };
type Snapshot = { fetchedAt: string; installation: unknown; data: KnowledgeSnapshot };

const sha256 = (bytes: Uint8Array) => createHash("sha256").update(bytes).digest("hex");
const transparent = new Set(["particle", "auxiliary", "copula", "symbol"]);
const dictionary = fileURLToPath(
  new URL("../../node_modules/@faanau/kuromoji/dict", import.meta.url),
);

const audit = async (root: string) => {
  const [scriptBytes, snapshotBytes] = await Promise.all([
    readFile(join(root, "scenes.json")),
    readFile(join(root, "knowledge.json")),
  ]);
  const { scenes } = JSON.parse(scriptBytes.toString("utf8")) as { scenes: Scene[] };
  const snapshot = JSON.parse(snapshotBytes.toString("utf8")) as Snapshot;
  if (!Array.isArray(scenes) || scenes.length === 0) throw new Error("No scenes");
  const ids = new Set<string>();
  for (const scene of scenes) {
    if (
      typeof scene.id !== "string" ||
      !scene.id.trim() ||
      ids.has(scene.id) ||
      !Array.isArray(scene.lines) ||
      scene.lines.length === 0 ||
      scene.lines.some(
        (turn) =>
          typeof turn.speaker !== "string" ||
          !turn.speaker.trim() ||
          typeof turn.japanese !== "string" ||
          !turn.japanese.trim(),
      )
    ) {
      throw new Error("Every scene needs a unique ID and nonempty spoken turns");
    }
    ids.add(scene.id);
  }
  if (
    typeof snapshot.fetchedAt !== "string" ||
    !Number.isFinite(Date.parse(snapshot.fetchedAt)) ||
    !Array.isArray(snapshot.data?.vocabulary) ||
    !Array.isArray(snapshot.data?.grammar)
  ) {
    throw new Error("Expected a dated Gafu knowledge snapshot");
  }

  const knowledge = snapshot.data;
  const knownGrammar = new Set(knowledge.grammar.map((item) => item.canonicalForm));
  const lexicon = knowledge.vocabulary.flatMap((word) => {
    const part =
      word.partOfSpeech === null ? null : parseBroadPartOfSpeech(word.partOfSpeech);
    return part === null
      ? []
      : [
          {
            word,
            part,
            lemma: normalizeJapanese(word.lemma),
            reading: normalizeReading(word.reading),
          },
        ];
  });
  const knownVocabulary = lexicon.flatMap<KnownVocabularyEntry>(
    ({ word, part, lemma, reading }) => {
      const identity = { lemma, reading, partOfSpeech: part };
      return word.source === "card" && word.senseIds.length > 0
        ? word.senseIds.map((senseId) => ({
            ...identity,
            scope: { kind: "oneSense" as const, senseId },
          }))
        : [{ ...identity, scope: { kind: "allSenses" as const } }];
    },
  );
  const analyzer = createKuromojiAnalyzer(() => loadKuromojiFromDirectory(dictionary));
  const lines = [];
  for (const scene of scenes) {
    for (const [index, turn] of scene.lines.entries()) {
      const id = `${scene.id}.t${String(index + 1).padStart(2, "0")}`;
      const analyzed = await analyzer.analyze(id, turn.japanese);
      if (!analyzed.ok) throw new Error(`${id}: analyzer ${analyzed.error.kind}`);
      const analysis = analyzed.value;
      const tokens = classifyKnownVocabulary(analysis, knownVocabulary).map(
        ({ token, status }) => {
          const lemma = normalizeJapanese(token.lemma);
          const reading = normalizeReading(token.lemma);
          const matches = lexicon
            .filter(
              (entry) =>
                entry.part === token.broadPartOfSpeech &&
                (entry.lemma === lemma || entry.reading === reading),
            )
            .map((entry) => entry.word);
          return { ...token, status, matches };
        },
      );
      const grammarFlags = declaredGrammarDetector
        .detect(analysis.normalizedText)
        .map((item) => ({
          canonicalForm: item.canonicalForm,
          spans: item.spans,
          known: knownGrammar.has(item.canonicalForm),
        }));
      lines.push({
        id,
        sceneId: scene.id,
        speaker: turn.speaker,
        japanese: turn.japanese,
        analysis: {
          analyzer: analyzer.name,
          normalizedText: analysis.normalizedText,
          tokens,
        },
        unresolvedVocabulary: tokens.filter(
          (token) =>
            !transparent.has(token.broadPartOfSpeech) && token.status !== "known",
        ),
        grammarFlags,
        unresolvedGrammar: grammarFlags.filter((flag) => !flag.known),
      });
    }
  }
  return {
    createdAt: new Date().toISOString(),
    knowledgeFetchedAt: snapshot.fetchedAt,
    installation: snapshot.installation,
    knowledgeSnapshotSha256: sha256(snapshotBytes),
    scriptSha256: sha256(scriptBytes),
    sceneCount: scenes.length,
    turnCount: lines.length,
    lines,
  };
};

const [directory, extra] = Bun.argv.slice(2);
if (!directory || extra)
  throw new Error("Usage: bun scripts/listening/audit.ts SESSION_DIR");
const root = resolve(directory);
const report = await audit(root);
const temporary = await mkdtemp(join(root, ".audit-"));
try {
  const path = join(temporary, "audit.json");
  await writeFile(path, `${JSON.stringify(report, null, 2)}\n`, {
    flag: "wx",
    mode: 0o600,
  });
  await chmod(path, 0o600);
  await rename(path, join(root, "audit.json"));
} finally {
  await rm(temporary, { recursive: true });
}
console.log(
  JSON.stringify({
    scenes: report.sceneCount,
    turns: report.turnCount,
    vocabularyFlags: report.lines.reduce(
      (sum, line) => sum + line.unresolvedVocabulary.length,
      0,
    ),
    grammarFlags: report.lines.reduce(
      (sum, line) => sum + line.unresolvedGrammar.length,
      0,
    ),
  }),
);
