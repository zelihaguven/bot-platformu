import { expect, test } from "vitest";
import { lines } from "./api";

function arriving(...parts: Uint8Array<ArrayBuffer>[]): ReadableStream<Uint8Array<ArrayBuffer>> {
  return new ReadableStream({
    start(stream) {
      parts.forEach((part) => stream.enqueue(part));
      stream.close();
    },
  });
}

test("satır, ağda ortasından ya da bir Türkçe harfin içinden bölünse de okunur", async () => {
  const bytes = new TextEncoder().encode('{"type":"text","text":"iğne"}\n{"type":"text","text":"ş"}');
  for (let cut = 1; cut < bytes.length; cut++) {
    const read = [];
    for await (const line of lines(arriving(bytes.slice(0, cut), bytes.slice(cut)))) read.push(line);
    expect(read).toEqual([
      { type: "text", text: "iğne" },
      { type: "text", text: "ş" },
    ]);
  }
});
