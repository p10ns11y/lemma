import katex from "katex";

const chunks = [];
for await (const chunk of process.stdin) {
  chunks.push(chunk);
}
const text = Buffer.concat(chunks).toString("utf8");
const formulas = JSON.parse(text);
if (!Array.isArray(formulas) || formulas.length === 0) {
  console.error("expected a JSON list of formulas");
  process.exit(1);
}
for (const formula of formulas) {
  if (typeof formula !== "string") {
    console.error("expected a JSON list of formulas");
    process.exit(1);
  }
  katex.renderToString(formula, {
    throwOnError: true,
    strict: "error",
  });
}
