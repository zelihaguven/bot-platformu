import { expect, test } from "vitest";
import { addressOf, type Place, readAddress } from "./address";

test("her ekranın adresi aynı ekranı geri açar", () => {
  const places: Place[] = [
    { at: "home" },
    { at: "talk", bot: 3 },
    { at: "new" },
    { at: "edit", bot: 3 },
    { at: "share", bot: 3 },
    { at: "submit", bot: 3 },
    { at: "market" },
    { at: "waiting" },
    { at: "company", bot: 3 },
    { at: "listing", listing: 3 },
  ];
  for (const place of places)
    expect(readAddress(new URL(addressOf(7, place), "http://localhost"))).toEqual({ user: 7, place });
});
