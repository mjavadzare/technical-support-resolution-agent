"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const { test } = require("node:test");
const { createResolveLocale } = require("../.frontend-test/locale.cjs");
const messages = JSON.parse(fs.readFileSync("support/locales/messages.json", "utf8"));
const arabic = JSON.parse(fs.readFileSync("support/locales/ar.json", "utf8"));
const languages = { en: "en-US", fa: "fa-IR", nl: "nl-NL", de: "de-DE", ja: "ja-JP", ar: "ar-EG" };
const order = ["fa", "nl", "de", "ja"];
const pack = (language) => ({ language, format_locale: languages[language], messages: Object.fromEntries(Object.entries(messages).map(([source, variants]) => [source, language === "en" ? source : language === "ar" ? arabic[source] : variants[order.indexOf(language)]])) });

test("exact decimal display preserves cents above Number's integer range in every locale", () => {
  const expected = { en: "99,999,999,999,999.99", fa: "۹۹٬۹۹۹٬۹۹۹٬۹۹۹٬۹۹۹٫۹۹", nl: "99.999.999.999.999,99", de: "99.999.999.999.999,99", ja: "99,999,999,999,999.99", ar: "٩٩٬٩٩٩٬٩٩٩٬٩٩٩٬٩٩٩٫٩٩" };
  for (const language of Object.keys(languages)) {
    const locale = createResolveLocale(pack(language));
    assert.equal(locale.decimal("99999999999999.99"), expected[language]);
    assert.equal(locale.decimal("0.05"), language === "fa" ? "۰٫۰۵" : language === "ar" ? "٠٫٠٥" : ["nl", "de"].includes(language) ? "0,05" : "0.05");
    assert.throws(() => locale.decimal("1,23"), TypeError);
  }
});

test("switching language updates existing formatters and substitutes user text only once", () => {
  const locale = createResolveLocale(pack("en"));
  const { t, number, date } = locale;
  assert.equal(t("Reason: {value}", { value: "<script>{value}</script>" }), "Reason: <script>{value}</script>");
  locale.setPack(pack("fa"));
  assert.equal(number(1234), "۱٬۲۳۴");
  assert.equal(t("Reason: {value}", { value: "日本語 {value}" }), "دلیل: 日本語 {value}");
  assert.match(date("2026-01-01T12:00:00Z"), /[۰-۹]/);
  locale.setPack(pack("ar"));
  assert.equal(number(1234), "١٬٢٣٤");
  assert.match(date("2026-01-01T12:00:00Z"), /٢٠٢٦/);
  assert.equal(t("Rows"), "الصفوف");
  locale.setPack(pack("de"));
  assert.equal(number(1234), "1.234");
  assert.equal(t("Rows"), "Zeilen");
});
