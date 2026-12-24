import { beforeEach, expect, test, vi } from "vitest";
import type { Answer } from "./api";
import { forgetOtherBots, savedTurns, saveTurn } from "./chats";

const answer = {
  text: "24 saatte bir",
  sentences: [],
  places: [],
  nearby: [],
  absent_codes: [],
  speech: [],
} as unknown as Answer;
const turn = (question: string) => ({ question, answer });

let full: boolean;

beforeEach(() => {
  full = false;
  const store: Record<string, string> = {};
  const methods = {
    getItem: (key: string) => store[key] ?? null,
    setItem: (key: string, value: string) => {
      if (full && JSON.parse(value).length > 2) throw new Error("yer yok");
      store[key] = value;
    },
    removeItem: (key: string) => delete store[key],
  };
  for (const [name, value] of Object.entries(methods)) Object.defineProperty(store, name, { value });
  vi.stubGlobal("localStorage", store);
});

const questions = (user: number, bot: number) => savedTurns(user, bot).map((saved) => saved.question);

test("bot başına son 30 soru kalır", () => {
  for (let i = 0; i < 32; i++) saveTurn(1, 1, turn(String(i)));
  expect(questions(1, 1)).toHaveLength(30);
  expect(questions(1, 1)[0]).toBe("2");
});

test("yer dolunca en eskisi gider", () => {
  full = true;
  ["a", "b", "c"].forEach((question) => saveTurn(1, 1, turn(question)));
  expect(questions(1, 1)).toEqual(["b", "c"]);
});

test("bozuk kayıt atlanır, sağlamı kalır", () => {
  localStorage.setItem("sohbet:1:1", JSON.stringify([null, { question: "x" }, turn("sağlam")]));
  localStorage.setItem("sohbet:1:2", "{bozuk");
  expect(questions(1, 1)).toEqual(["sağlam"]);
  expect(questions(1, 2)).toEqual([]);
});

test("kapanan botun sohbeti silinir, başka kişininki kalır", () => {
  saveTurn(1, 1, turn("a"));
  saveTurn(1, 2, turn("b"));
  saveTurn(11, 2, turn("c"));
  forgetOtherBots(1, [1]);
  expect([questions(1, 1), questions(1, 2), questions(11, 2)]).toEqual([["a"], [], ["c"]]);
});
