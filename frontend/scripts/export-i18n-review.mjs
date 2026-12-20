import { readFileSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const rootDir = resolve(here, "../..");
const messagesDir = resolve(here, "../src/messages");

const en = JSON.parse(readFileSync(resolve(messagesDir, "en.json"), "utf8"));
const te = JSON.parse(readFileSync(resolve(messagesDir, "te.json"), "utf8"));
const hi = JSON.parse(readFileSync(resolve(messagesDir, "hi.json"), "utf8"));

function flattenStrings(obj, prefix = "") {
  const out = {};
  for (const [key, val] of Object.entries(obj)) {
    const full = prefix ? `${prefix}.${key}` : key;
    if (typeof val === "string") {
      out[full] = val;
    } else if (val && typeof val === "object" && !Array.isArray(val)) {
      Object.assign(out, flattenStrings(val, full));
    }
  }
  return out;
}

function csvCell(text) {
  const escaped = String(text ?? "").replaceAll('"', '""');
  return `"${escaped}"`;
}

const flatEn = flattenStrings(en);
const flatTe = flattenStrings(te);
const flatHi = flattenStrings(hi);

const lines = ["key,en,te,hi,notes"];
for (const key of Object.keys(flatEn)) {
  const enStr = flatEn[key] ?? "";
  const teStr = flatTe[key] ?? "";
  const hiStr = flatHi[key] ?? "";
  const notes = [];
  if (enStr.length >= 8 && teStr.length > enStr.length * 1.6) {
    notes.push(`te>${(teStr.length / enStr.length).toFixed(2)}x`);
  }
  if (enStr.length >= 8 && hiStr.length > enStr.length * 1.6) {
    notes.push(`hi>${(hiStr.length / enStr.length).toFixed(2)}x`);
  }
  notes.push("pending_native_review");
  lines.push(
    [key, enStr, teStr, hiStr, notes.join("; ")].map(csvCell).join(","),
  );
}

const outPath = resolve(rootDir, "docs/i18n-review-export.csv");
writeFileSync(outPath, `${lines.join("\n")}\n`, "utf8");
console.log(`Exported ${Object.keys(flatEn).length} keys to ${outPath}`);
