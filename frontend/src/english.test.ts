import { expect, test } from "vitest";
import { serverSentences } from "./english";
import { inEnglish } from "./texts";

const files = import.meta.glob<string>("../../src/bot/**/*.py", { query: "?raw", import: "default", eager: true });
// İzin cümlelerinin sonundaki noktayı sunucu sonradan koyar.
// Python yan yana duran iki dizgeyi birleştirir; cümle satır sonunda bölünmüş olabilir.
const server = Object.values(files)
  .join("\n")
  .replace(/"\s*\n\s*f?"/g, "");

test("karşılığı yazılan her cümle sunucuda duruyor", () => {
  const gone = Object.keys(serverSentences).filter((sentence) =>
    sentence
      .replace(/\.$/, "")
      .split("{}")
      .some((part) => !server.includes(part)),
  );
  expect(gone).toEqual([]);
});

test("ad ve sayı olduğu gibi geçer, bilinmeyen yazı aynen kalır", () => {
  expect(inEnglish("Beden tablosu sayfası, satır 12")).toBe("sheet Beden tablosu, row 12");
  expect(inEnglish("3 resim ya da gömülü dosya okunamadı.")).toBe("Pictures or embedded files not read: 3.");
  expect(inEnglish("Bel 42 cm.")).toBe("Bel 42 cm.");
});
