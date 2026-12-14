"use strict";

// Pure formatting functions are also exercised by the offline Node test runner.
function createResolveLocale(initial) {
  let pack = initial;
  const t = (source, values = {}) => (pack.messages[source] ?? source).replace(/\{([a-z_]+)\}/g, (match, key) => Object.hasOwn(values, key) ? String(values[key]) : match);
  const number = (value) => new Intl.NumberFormat(pack.format_locale).format(value);
  const date = (value) => value ? new Intl.DateTimeFormat(pack.format_locale, { dateStyle: "medium", timeStyle: "short" }).format(new Date(value)) : t("Pending");
  function decimal(value) {
    // Aggregate amounts can exceed Number's exact cents range. Never parseFloat.
    if (!/^[0-9]+\.[0-9]{2}$/.test(value)) throw new TypeError("Invalid canonical amount");
    const [integer, fraction] = value.split(".");
    const parts = new Intl.NumberFormat(pack.format_locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 }).formatToParts(0);
    const separator = parts.find((part) => part.type === "decimal").value;
    const digit = new Intl.NumberFormat(pack.format_locale, { useGrouping: false });
    return number(BigInt(integer)) + separator + [...fraction].map((char) => digit.format(Number(char))).join("");
  }
  return { t, number, date, decimal, get pack() { return pack; }, setPack(next) { pack = next; } };
}
if (typeof module !== "undefined" && module.exports) module.exports = { createResolveLocale };
if (typeof document !== "undefined") window.ResolveLocale = createResolveLocale(JSON.parse(document.getElementById("locale-catalog").textContent));
