import katex from "katex";

const chunks = [];
for await (const chunk of process.stdin) {
  chunks.push(chunk);
}
const text = Buffer.concat(chunks).toString("utf8");
const math = /\$([^$]*)\$/g;
let match;
let count = 0;
while ((match = math.exec(text)) !== null) {
  katex.renderToString(match[1], {
    throwOnError: true,
    strict: "error",
  });
  count += 1;
}
if (count === 0) {
  console.error("no math to render");
  process.exit(1);
}
