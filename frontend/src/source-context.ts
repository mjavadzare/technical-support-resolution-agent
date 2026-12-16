// Shared deny-only rule data; independently executed at the browser boundary.
import rules from "../../clinical/source-context-v1.json";

export { rules as sourceContextRules };
function normalizeMatchLine(raw: string): string {
  return raw
    .normalize("NFKC")
    .replace(/\p{Cf}/gu, "")
    .toLowerCase()
    .replace(/ß/g, "ss")
    .replace(/[ \t]+/g, " ")
    .replace(/^[\s#*_\-•]+/u, "");
}

export function contextReasons(text: string, subjectMatches: boolean): string[] {
  const reasons = new Set<string>();
  for (const raw of text.split(/\r\n|[\r\n\u0085\u2028\u2029]/u)) {
    let line = normalizeMatchLine(raw);
    if (rules.quote_prefixes.some(prefix => line.startsWith(prefix))) reasons.add("QUOTED_SOURCE");
    const colon = line.indexOf(":");
    if (colon >= 0 && rules.wrappers.includes(line.slice(0, colon).trim())) {
      line = line.slice(colon + 1).trim();
      if (rules.quote_prefixes.some(prefix => line.startsWith(prefix))) reasons.add("QUOTED_SOURCE");
    }
    for (const [code, prefixes] of Object.entries(rules.prefixes)) {
      if (prefixes.some(prefix => line.startsWith(prefix))) reasons.add(code);
    }
  }
  if (!subjectMatches) reasons.add("SUBJECT_UNRESOLVED");
  return [...reasons].sort();
}
