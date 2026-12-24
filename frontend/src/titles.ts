// Uzun belge adının kaynak düğmesinde görünen kısmı.

const FITS = 32;

const wordsOf = (title: string) => title.toLocaleLowerCase("tr").match(/[\p{L}\p{N}]+/gu) ?? [];

// Aynı yerden gelen dosyaların adları uzun ve birbirine benzer olur. Ad, botun öteki belgelerinde
// geçmeyen ilk kelimeden başlar; sığmayan sonunu ekran keser.
export function shortTitle(title: string, all: string[]): string {
  if (title.length <= FITS) return title;
  const elsewhere = new Set(all.filter((other) => other !== title).flatMap(wordsOf));
  for (const { 0: word, index } of title.matchAll(/[\p{L}\p{N}]+/gu)) {
    if (!elsewhere.has(word.toLocaleLowerCase("tr"))) return index ? `…${title.slice(index)}` : title;
  }
  return title;
}
