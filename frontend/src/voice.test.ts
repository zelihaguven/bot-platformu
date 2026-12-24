import { expect, test } from "vitest";
import { SpeechDetector } from "./voice";

// Verilen sesi, süresi (ms) dolana ya da söz bitene kadar dinletir.
function hear(detector: SpeechDetector, level: number, ms: number): boolean {
  for (let heard = 0; heard < ms; heard += 50) if (detector.step(level, 50)) return true;
  return false;
}

test("gürültülü yerde de sözün bittiği anlaşılır", () => {
  const detector = new SpeechDetector();
  expect(hear(detector, 0.05, 1000)).toBe(false);
  expect(hear(detector, 0.4, 1500)).toBe(false);
  expect(hear(detector, 0.05, 1000)).toBe(true);
});

test("kısa bir tıkırtı söz sayılmaz", () => {
  const detector = new SpeechDetector();
  hear(detector, 0.01, 500);
  hear(detector, 0.5, 100);
  expect(hear(detector, 0.01, 2000)).toBe(false);
  expect(detector.heard).toBe(false);
});
