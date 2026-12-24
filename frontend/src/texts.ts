// Seçilen dilin yazıları. Dil bu tarayıcıda saklanır, değişince sayfa yeniden açılır.

import { english, serverSentences } from "./english";
import { turkish } from "./turkish";

const KEY = "dil";

function savedLanguage(): string | null {
  try {
    return localStorage.getItem(KEY);
  } catch {
    return null; // Depo kapalıysa ekran Türkçe kalır.
  }
}

export const t = savedLanguage() === "en" ? english : turkish;

const patterns = Object.entries(serverSentences).map(([sentence, translation]) => {
  const parts = sentence.split("{}").map((part) => part.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  return [new RegExp(`^${parts.join("(.+)")}$`, "s"), translation] as const;
});

// Sunucunun Türkçe yazdığı hazır cümle. Listede olmayan yazı, örneğin botun cevabı, aynen kalır.
export function inEnglish(text: string): string {
  for (const [pattern, translation] of patterns) {
    const found = pattern.exec(text);
    if (found) {
      let filled = 0;
      return translation.replace(/\{\}/g, () => found[++filled]!);
    }
  }
  return text;
}

export const fromServer = (text: string): string => (t === english ? inEnglish(text) : text);

export function switchLanguage(): void {
  try {
    localStorage.setItem(KEY, t.otherLanguage.code);
  } catch {
    return;
  }
  location.reload();
}
