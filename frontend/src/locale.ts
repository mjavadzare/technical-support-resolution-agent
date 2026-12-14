import type { Catalog } from "./contracts";

// Pure formatting functions are also exercised by the offline Node test runner.
export function createResolveLocale(initial: Catalog) {
  let pack = initial;
  const t = (source: string, values: Record<string, string | number> = {}) => (pack.messages[source] ?? source).replace(/\{([a-z_]+)\}/g, (match: string, key: string) => Object.hasOwn(values, key) ? String(values[key]) : match);
  const number = (value: number | bigint) => new Intl.NumberFormat(pack.format_locale).format(value);
  const date = (value: string | null) => value ? new Intl.DateTimeFormat(pack.format_locale, { dateStyle: "medium", timeStyle: "short" }).format(new Date(value)) : t("Pending");
  function decimal(value: string) {
    // Aggregate amounts can exceed Number's exact cents range. Never parseFloat.
    if (!/^[0-9]+\.[0-9]{2}$/.test(value)) throw new TypeError("Invalid canonical amount");
    const integer = value.slice(0, -3), fraction = value.slice(-2);
    const parts = new Intl.NumberFormat(pack.format_locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 }).formatToParts(0);
    const separator = parts.find((part) => part.type === "decimal")?.value ?? ".";
    const digit = new Intl.NumberFormat(pack.format_locale, { useGrouping: false });
    return number(BigInt(integer)) + separator + [...fraction].map((char) => digit.format(Number(char))).join("");
  }
  return { t, number, date, decimal, get pack() { return pack; }, setPack(next: Catalog) { pack = next; } };
}
