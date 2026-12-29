import katex from "katex";

const chunks = [];
for await (const chunk of process.stdin) {
  chunks.push(chunk);
}
const text = Buffer.concat(chunks).toString("utf8");
const parts = extractMath(text);
if (parts.length === 0) {
  console.error("no math to render");
  process.exit(1);
}
for (const part of parts) {
  katex.renderToString(part, {
    throwOnError: true,
    strict: "error",
  });
}

function extractMath(source) {
  const parts = [];
  let index = 0;
  while (index < source.length) {
    if (source[index] === "$" && !isEscaped(source, index)) {
      const start = index + 1;
      let end = start;
      while (end < source.length && !(source[end] === "$" && !isEscaped(source, end))) {
        end += 1;
      }
      if (end >= source.length) {
        throw new Error("unclosed math");
      }
      parts.push(source.slice(start, end));
      index = end + 1;
    } else {
      index += 1;
    }
  }
  return parts;
}

function isEscaped(source, index) {
  let slashes = 0;
  for (let cursor = index - 1; cursor >= 0 && source[cursor] === "\\"; cursor -= 1) {
    slashes += 1;
  }
  return slashes % 2 === 1;
}
