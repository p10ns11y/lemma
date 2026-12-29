import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import katex from "katex";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const TABLE = join(ROOT, "src/lemma/latex_chars.py");

const SPECIAL = {
  "\\": "\\textbackslash{}",
  "{": "\\{",
  "}": "\\}",
  "$": "\\$",
  "%": "\\%",
  "&": "\\&",
  "#": "\\#",
  "_": "\\_",
  "^": "\\^{}",
  "~": "\\textasciitilde{}",
};

function escapeChar(char) {
  return SPECIAL[char] ?? char;
}

function parseRanges(source, name) {
  const match = source.match(
    new RegExp(`${name}: tuple\\[tuple\\[int, \\.\\.\\.\\], \\.\\.\\.\\] = \\(([\\s\\S]*?)\\n\\)`),
  );
  if (!match) {
    throw new Error(`missing ${name}`);
  }
  const codes = [];
  for (const line of match[1].split("\n")) {
    const item = line.trim();
    if (!item) {
      continue;
    }
    const parts = item
      .replace(/^\(/, "")
      .replace(/\),?$/, "")
      .split(",")
      .map((part) => part.trim())
      .filter((part) => part.length > 0)
      .map((part) => Number(part));
    if (parts.length === 1) {
      codes.push(parts[0]);
    } else if (parts.length === 2) {
      for (let code = parts[0]; code <= parts[1]; code++) {
        codes.push(code);
      }
    } else {
      throw new Error(`bad range ${item}`);
    }
  }
  return codes;
}

function render(formula) {
  katex.renderToString(formula, {
    throwOnError: true,
    strict: "error",
  });
}

function main() {
  const source = readFileSync(TABLE, "utf8");
  const math = parseRanges(source, "MATH_NAME_RANGES");
  const text = parseRanges(source, "TEXT_RANGES");
  if (math.length === 0 || text.length === 0) {
    throw new Error("character table is empty");
  }
  for (const code of math) {
    const escaped = escapeChar(String.fromCodePoint(code));
    render(`\\mathit{${escaped}}`);
    render(`\\mathtt{${escaped}}`);
  }
  for (const code of text) {
    const escaped = escapeChar(String.fromCodePoint(code));
    render(`\\text{${escaped}}`);
  }
}

main();
