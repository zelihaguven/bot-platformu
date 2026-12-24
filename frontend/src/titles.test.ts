import { expect, test } from "vitest";
import { shortTitle } from "./titles";

const sheets = [
  "Örnek Tekstil - KIŞ27 - Föy 4471203 - Fabrika 990011 - Onaylı ölçüler 12 Ekim 2026",
  "Örnek Tekstil - KIŞ27 - Föy 4471309 - Fabrika 990011 - Onaylı ölçüler 26 Ekim 2026",
];

test("birbirine benzeyen uzun adlardan yalnız belgeye özel numara kalır", () => {
  expect(sheets.map((title) => shortTitle(title, sheets))).toEqual(["4471203", "4471309"]);
});

test("aynı modelin iki föyü aynı görünmez, numarası yine başta durur", () => {
  const revised = "4471203 - Örnek Tekstil - Fabrika 990011 - Düzeltilmiş ölçüler";
  const all = [...sheets, revised];
  const [first, , second] = all.map((title) => shortTitle(title, all));
  expect(first).toMatch(/^4471203 - /);
  expect(second).toMatch(/^4471203 - /);
  expect(first).not.toBe(second);
});

test("numarası olmayan uzun ad, öteki belgelerde geçmeyen ilk kelimeden başlar", () => {
  const manuals = ["Örnek Tekstil kalite el kitabı, kesim bölümü", "Örnek Tekstil kalite el kitabı, dikim bölümü"];
  expect(manuals.map((title) => shortTitle(title, manuals))).toEqual(["…kesim bölümü", "…dikim bölümü"]);
});

test("kısa ad, tek belge ve ayırt edilemeyen ad olduğu gibi kalır", () => {
  const long = "Kesim, dikim ve ütü bölümleri için ortak kalite talimatı";
  expect(shortTitle("Dikim el kitabı", ["Dikim el kitabı", "Kalite el kitabı"])).toBe("Dikim el kitabı");
  expect(shortTitle(long, [long])).toBe(long);
  expect(shortTitle(long, [long, `${long} (eski)`])).toBe(long);
});
