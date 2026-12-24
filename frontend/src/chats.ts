// Eski sohbetler yalnız bu tarayıcıda durur, sunucuya gitmez. Kişi ve bot başına ayrı tutulur.

import type { Answer } from "./api";

export type SavedTurn = { question: string; answer: Answer };

const LIMIT = 30; // Tarayıcının yeri sınırlı; bot başına son 30 soru kalır.

const keyOf = (user: number, bot: number | "") => `sohbet:${user}:${bot}`;

// Saklanan kayıt değiştirilmiş ya da eski biçimde olabilir; ekranın bekledikleri yoksa atlanır.
function usable(turn: any): turn is SavedTurn {
  const answer = turn?.answer;
  return (
    typeof turn?.question === "string" &&
    typeof answer?.text === "string" &&
    Array.isArray(answer.absent_codes) &&
    Array.isArray(answer.sentences) &&
    answer.sentences.every((sentence: any) => typeof sentence?.text === "string") &&
    [answer.places, answer.nearby, answer.speech].every(Array.isArray) &&
    [...answer.places, ...answer.nearby].every(
      (place: any) => typeof place?.title === "string" && Array.isArray(place.quotes),
    )
  );
}

export function savedTurns(user: number, bot: number): SavedTurn[] {
  try {
    const turns = JSON.parse(localStorage.getItem(keyOf(user, bot)) ?? "[]");
    return Array.isArray(turns) ? turns.filter(usable) : [];
  } catch {
    return []; // Bozuk kayıt ya da kapalı depo: sohbet boş başlar.
  }
}

export function saveTurn(user: number, bot: number, turn: SavedTurn): void {
  const turns = [...savedTurns(user, bot), turn].slice(-LIMIT);
  while (turns.length) {
    try {
      return localStorage.setItem(keyOf(user, bot), JSON.stringify(turns));
    } catch {
      turns.shift(); // Yer dolduysa en eskisi gider.
    }
  }
}

export function forgetChat(user: number, bot: number): void {
  try {
    localStorage.removeItem(keyOf(user, bot));
  } catch {
    // Depo kapalıysa saklanan sohbet de yoktur.
  }
}

// Silinen ya da artık kişiye açık olmayan botun sohbeti geride kalmaz.
export function forgetOtherBots(user: number, bots: number[]): void {
  const kept = new Set(bots.map((bot) => keyOf(user, bot)));
  let keys: string[] = [];
  try {
    keys = Object.keys(localStorage);
  } catch {
    return; // Depo kapalıysa silinecek sohbet de yoktur.
  }
  for (const key of keys) {
    if (key.startsWith(keyOf(user, "")) && !kept.has(key)) localStorage.removeItem(key);
  }
}
