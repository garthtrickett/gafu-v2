import { expect, test } from "bun:test";
import { mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const scan = fileURLToPath(new URL("./audit.ts", import.meta.url));
const reviewer = fileURLToPath(new URL("./review.py", import.meta.url));

test("a blocked draft reports every flag and can advance without restarting", () => {
  const root = mkdtempSync(join(tmpdir(), "gafu-listening-"));
  const write = (name: string, value: unknown) =>
    writeFileSync(join(root, name), JSON.stringify(value));
  const read = (name: string) => JSON.parse(readFileSync(join(root, name), "utf8"));
  const scanner = () => Bun.spawnSync([process.execPath, scan, root]);
  const review = (...args: string[]) =>
    Bun.spawnSync(["python3", "-B", reviewer, root, ...args]);
  const scenes = (lastTwo: readonly string[]) => ({
    scenes: [
      {
        id: "s001",
        lines: ["猫？", ...lastTwo].map((japanese, index) => ({
          speaker: index === 1 ? "Ken" : "Yuki",
          japanese,
        })),
      },
    ],
  });
  try {
    const snapshot = {
      fetchedAt: "2026-11-30T00:00:00.000Z",
      data: {
        vocabulary: [
          {
            key: "cat",
            lemma: "猫",
            reading: "ねこ",
            meaning: "cat",
            partOfSpeech: "noun",
            source: "baseline",
            senseIds: [],
          },
        ],
        grammar: [{ canonicalForm: "だ" }],
      },
    };
    write("knowledge.json", snapshot);
    write("scenes.json", scenes(["駅。", "電車。"]));
    expect(scanner().exitCode).toBe(0);
    expect(review().exitCode).toBe(2);
    const queue = read("review-queue.json");
    expect(queue.unresolved).toMatchObject([
      { lineId: "s001.t02", flag: { surface: "駅" } },
      { lineId: "s001.t03", flag: { surface: "電車" } },
    ]);
    expect(read("audit.json").reviewDecisions).toMatchObject([
      { lineId: "s001.t01", flag: { surface: "?" } },
    ]);
    expect(statSync(join(root, "review-queue.json")).mode & 0o777).toBe(0o600);
    expect(review("--verify").exitCode).toBe(1);

    write("review-decisions.json", [
      {
        ...queue.unresolved[0],
        reason: "Invalid attempt to relabel an unknown word.",
        evidence: { knownVocabularyKey: "cat" },
      },
    ]);
    expect(review().exitCode).toBe(2);
    expect(read("review-queue.json").discardedDecisions).toHaveLength(1);
    expect(read("review-queue.json").unresolved).toHaveLength(2);

    write("scenes.json", scenes(["猫。", "猫だ。"]));
    expect(review("--verify").exitCode).toBe(1);
    expect(scanner().exitCode).toBe(0);
    expect(review().exitCode).toBe(0);
    expect(read("review-queue.json").unresolved).toEqual([]);
    expect(read("review-queue.json").discardedDecisions).toHaveLength(1);
    expect(review("--verify").exitCode).toBe(0);

    write("knowledge.json", {
      ...snapshot,
      data: { ...snapshot.data, vocabulary: [] },
    });
    expect(review("--verify").exitCode).toBe(1);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
}, 40_000);
