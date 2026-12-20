const ACCENT_MAP: Record<string, string> = {
  a: "ȧ",
  b: "ƀ",
  c: "ƈ",
  d: "ḓ",
  e: "ḗ",
  f: "ƒ",
  g: "ɠ",
  h: "ħ",
  i: "ī",
  j: "ĵ",
  k: "ķ",
  l: "ŀ",
  m: "ḿ",
  n: "ƞ",
  o: "ǿ",
  p: "ƥ",
  q: "ʠ",
  r: "ř",
  s: "ş",
  t: "ŧ",
  u: "ŭ",
  v: "ṽ",
  w: "ẇ",
  x: "ẋ",
  y: "ẏ",
  z: "ẑ",
  A: "Ȧ",
  B: "Ɓ",
  C: "Ƈ",
  D: "Ḓ",
  E: "Ḗ",
  F: "Ƒ",
  G: "Ɠ",
  H: "Ħ",
  I: "Ī",
  J: "Ĵ",
  K: "Ķ",
  L: "Ŀ",
  M: "Ḿ",
  N: "Ƞ",
  O: "Ǿ",
  P: "Ƥ",
  Q: "Ɋ",
  R: "Ř",
  S: "Ş",
  T: "Ŧ",
  U: "Ŭ",
  V: "Ṽ",
  W: "Ẇ",
  X: "Ẋ",
  Y: "Ẏ",
  Z: "Ẑ",
};

/**
 * Pseudo-localize an ICU string while preserving `{placeholder}` names and ICU plural blocks.
 * Any literal English rendered without brackets/accents in screenshots stands out immediately.
 */
export function pseudoizeIcuString(input: string): string {
  let depth = 0;
  let inTag = false;
  let inPluralBody = false;
  let out = "";

  for (let i = 0; i < input.length; i += 1) {
    const ch = input[i]!;
    if (ch === "<") {
      inTag = true;
      out += ch;
      continue;
    }
    if (ch === ">") {
      inTag = false;
      out += ch;
      continue;
    }
    if (inTag) {
      out += ch;
      continue;
    }
    if (ch === "{") {
      depth += 1;
      out += ch;
      if (depth >= 2) {
        inPluralBody = true;
      }
      continue;
    }
    if (ch === "}") {
      depth = Math.max(0, depth - 1);
      if (depth < 2) {
        inPluralBody = false;
      }
      out += ch;
      continue;
    }
    if (depth > 0 && !inPluralBody) {
      out += ch;
      continue;
    }
    out += ACCENT_MAP[ch] ?? ch;
  }

  return `[⟦${out}⟧]`;
}

export function pseudoizeCatalog<T>(node: T): T {
  if (typeof node === "string") {
    return pseudoizeIcuString(node) as T;
  }
  if (Array.isArray(node)) {
    return node.map((item) => pseudoizeCatalog(item)) as T;
  }
  if (node && typeof node === "object") {
    const out: Record<string, unknown> = {};
    for (const [key, value] of Object.entries(node)) {
      out[key] = pseudoizeCatalog(value);
    }
    return out as T;
  }
  return node;
}
