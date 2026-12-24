// Sunucuyla konuşma. Alan adları docs/ekran-sunucu.md ile aynıdır.

export type User = { id: number; name: string; department: string | null; is_admin: boolean };

export type Bot = {
  id: number;
  name: string;
  icon: string;
  audience: string;
  company: boolean;
  editable: boolean;
  pinned: boolean;
  shared_by: string | null;
  unopened: boolean;
  uses_documents: boolean;
  documents: string[];
};

type Options = { question_limit: number; has_voice: boolean; has_photos: boolean; test_model: boolean };

export type Home = {
  side: { users: User[]; user: User | null; bots: Bot[]; waiting: number };
  options: Options;
};

export type Place = { title: string; place: string; chunk_id: number; quotes: string[] };

export type Answer = {
  kind: "answer" | "clarify" | "unclear" | "not_found" | "unreadable" | "general" | "about";
  text: string;
  sentences: { text: string; unconfirmed: boolean }[];
  places: Place[];
  // Cevap bulunamadıysa bakılabilecek yakın yerler.
  nearby: Place[];
  understood: string;
  question: string;
  absent_codes: string[];
  documents_withheld: boolean;
  speech: string[];
};

export type Earlier = { question: string; reply: string; clarifying: boolean };

export type Cited = { chunk: number; quotes: string[]; cited?: number };

export type Part = {
  title: string;
  place: string;
  passages: { heading: string; pieces: { text: string; marked: boolean }[] }[];
  rows: { number: number; names: string[]; values: string[]; marked: boolean }[];
  previous: number | null;
  next: number | null;
  picture: {
    width: number;
    height: number;
    marks: [left: number, top: number, width: number, height: number][];
  } | null;
  chunk: number;
  cited: number;
  quotes: string[];
};

// message, sunucunun ekranda gösterilsin diye yazdığı cümledir; yoksa boştur. code, ikinci dilde
// kendi cümlemizi seçmek içindir.
export class Refused extends Error {
  constructor(
    message = "",
    readonly code = "",
    readonly places: Place[] = [],
  ) {
    super(message);
  }
}

async function checked(response: Response): Promise<Response> {
  if (response.ok) return response;
  const body = await response.json().catch(() => null);
  throw new Refused(typeof body?.detail === "string" ? body.detail : "", body?.code);
}

function send(
  method: "POST" | "PUT",
  path: string,
  user: number,
  body: object,
  signal?: AbortSignal,
): Promise<Response> {
  return fetch(`${path}?user=${user}`, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  }).then(checked);
}

export async function readHome(user?: number, bot?: number): Promise<Home> {
  const asked = new URLSearchParams();
  if (user) asked.set("user", String(user));
  if (bot) asked.set("bot", String(bot));
  return (await checked(await fetch(`/api/home?${asked}`))).json();
}

export async function findBots(user: number, question: string): Promise<number[]> {
  return (await (await send("POST", "/api/find-bot", user, { question })).json()).bots;
}

type Line =
  | { type: "text"; text: string }
  | { type: "done"; answer: Answer }
  | { type: "error"; detail: string; code: string; places: Place[] };

// Cevap yazılırken onText metnin o ana kadarki bütün halini alır.
export async function ask(
  user: number,
  asked: { bot: number; question: string; earlier?: Earlier },
  onText: (text: string) => void,
  signal: AbortSignal,
): Promise<Answer> {
  const response = await send("POST", "/api/ask", user, asked, signal);
  let written = "";
  for await (const line of lines(response.body!)) {
    if (line.type === "done") return line.answer;
    if (line.type === "error") throw new Refused(line.detail, line.code, line.places);
    written += line.text;
    onText(written);
  }
  throw new Refused(); // Bağlantı cevap bitmeden koptu.
}

export async function* lines(body: ReadableStream<Uint8Array<ArrayBuffer>>): AsyncGenerator<Line> {
  const reader = body.pipeThrough(new TextDecoderStream()).getReader();
  let rest = "";
  for (;;) {
    const { done, value } = await reader.read();
    const ready = (rest + (value ?? "")).split("\n");
    rest = done ? "" : ready.pop()!;
    for (const line of ready) if (line) yield JSON.parse(line);
    if (done) return;
  }
}

export async function readSource(user: number, bot: number, cited: Cited): Promise<Part> {
  return (await send("POST", "/api/source", user, { bot, ...cited })).json();
}

export async function setPinned(user: number, bot: number, pinned: boolean): Promise<void> {
  await send("PUT", `/api/bots/${bot}/pin`, user, { pinned });
}
