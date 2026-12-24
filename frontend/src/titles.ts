// Uzun belge adının kaynak düğmesinde görünen kısmı.

const FITS = 32;
const WORD = /[\p{L}\p{N}]+/gu;

const lower = (word: string) => word.toLocaleLowerCase("tr");
// Model ya da belge numarası gibi: yıl ve sezon ("2027", "KIŞ27") sayılmaz.
const isCode = (word: string) => /\d{4}/.test(word) && word.length > 4;

// Aynı yerden gelen dosyaların adları uzun ve birbirine benzer olur. Böyle adın, botun en az
// belgesinde geçen numarası gösterilir. Numarası yoksa ad, ötekilerde geçmeyen ilk kelimeden başlar.
export function shortTitle(title: string, all: string[]): string {
  if (title.length <= FITS) return title;
  const others = all.filter((other) => other !== title).map((other) => new Set(lower(other).match(WORD)));
  const seenIn = (word: string) => others.filter((words) => words.has(lower(word))).length;
  const words = [...title.matchAll(WORD)].map(({ 0: word, index }) => ({ word, index, seen: seenIn(word) }));

  const [code] = words.filter(({ word }) => isCode(word)).sort((a, b) => a.seen - b.seen);
  if (code?.seen === 0) return code.word;
  // Numara başka belgede de geçiyor (aynı modelin iki föyü): tek başına belgeyi ayırmaz.
  if (code && code.seen < others.length) return title.slice(code.index);

  const first = words.find(({ seen }) => seen === 0);
  return others.length && first?.index ? `…${title.slice(first.index)}` : title;
}
