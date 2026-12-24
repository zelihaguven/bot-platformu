import { expect, test } from "vitest";
import { shortTitle } from "./titles";

test("uzun ad, öteki belgelerde geçmeyen ilk kelimeden başlar", () => {
  const sheets = [
    "Örnek Tekstil - Kış 2027 - Föy 4471203 - Onaylı ölçüler",
    "Örnek Tekstil - Kış 2027 - Föy 4471309 - Onaylı ölçüler",
  ];
  expect(sheets.map((title) => shortTitle(title, sheets))).toEqual([
    "…4471203 - Onaylı ölçüler",
    "…4471309 - Onaylı ölçüler",
  ]);
});

test("kısa ad, tek belge ve ayırt edilemeyen ad olduğu gibi kalır", () => {
  const long = "Kesim, dikim ve ütü bölümleri için ortak kalite talimatı";
  expect(shortTitle("Dikim el kitabı", ["Dikim el kitabı", "Kalite el kitabı"])).toBe("Dikim el kitabı");
  expect(shortTitle(long, [long])).toBe(long);
  expect(shortTitle(long, [long, `${long} (eski)`])).toBe(long);
});
