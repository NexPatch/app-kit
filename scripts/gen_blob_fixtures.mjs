// The agent faces' fidelity fixture (infra plan 057): blobSvg from
// AgenticOS's own TypeScript for a set of handles, colour slots and options,
// written to tests/fixtures/agenticos-blobs.json. nexpatch_app.faces must draw
// the same documents (tests/test_faces.py).
//
//   cp <agenticos>/frontend/src/lib/avatar-blob.ts /tmp/x/avatar-blob.ts
//   (replace its import of ./avatar-color with: const AVATAR_COLOR_COUNT = 10;)
//   node scripts/gen_blob_fixtures.mjs /tmp/x/avatar-blob.ts > tests/fixtures/agenticos-blobs.json
//
// Node 23.6 or later runs the TypeScript directly (type stripping).
import { createHash } from "node:crypto";

const source = process.argv[2];
const blob = await import(source);
const seeds = [
  "iris", "lina", "bruno", "nora", "platform-docs", "architect", "ada", "otto",
  "grace", "mira", "a", "", "agent-42", "Ünïcødé-✓", "😀-emoji",
];
const slots = [null, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 0, 11, 2.5];
const options = [
  {},
  { background: false, motion: false },
  { background: false, motion: false, thinking: true },
  { thinking: true, size: 56 },
];
const sha = (text) => createHash("sha256").update(text, "utf8").digest("hex");
const cases = [];
for (const seed of seeds)
  for (const slot of slots)
    for (const opts of options)
      cases.push({ seed, slot, opts, sha256: sha(blob.blobSvg(seed, slot, opts)) });
const colours = blob.AVATAR_SLOT_OKLCH.map((lch) => blob.oklchToHex(...lch));
// A few whole documents, to read and to show a difference when one appears.
const whole = [
  ["iris", null, {}],
  ["iris", 3, { background: false, motion: false }],
  ["platform-docs", 7, { background: false, motion: false, thinking: true }],
].map(([seed, slot, opts]) => ({ seed, slot, opts, svg: blob.blobSvg(seed, slot, opts) }));
process.stdout.write(JSON.stringify({ colours, whole, cases }) + "\n");
