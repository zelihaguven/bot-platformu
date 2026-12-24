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

export type Home = {
  users: User[];
  user: User | null;
  bots: Bot[];
  waiting: number;
  question_limit: number;
  has_voice: boolean;
  has_photos: boolean;
  test_model: boolean;
};

export type Place = { title: string; place: string; chunk_id: number; quotes: string[] };

export type Answer = {
  kind: "answer" | "clarify" | "unclear" | "not_found" | "unreadable" | "general" | "about";
  text: string;
  sentences: { text: string; unconfirmed: boolean }[];
  places: Place[];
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
    marks: { left: number; top: number; width: number; height: number }[];
  } | null;
  chunk: number;
  cited: number;
  quotes: string[];
};

// message, sunucunun ekranda gösterilsin diye yazdığı cümledir; yoksa boştur.
export class Refused extends Error {
  constructor(
    message = "",
    readonly places: Place[] = [],
  ) {
    super(message);
  }
}

async function checked(response: Response): Promise<Response> {
  if (response.ok) return response;
  const body = await response.json().catch(() => null);
  throw new Refused(typeof body?.detail === "string" ? body.detail : "");
}

function post(path: string, user: number, body: object, signal?: AbortSignal): Promise<Response> {
  return fetch(`${path}?user=${user}`, {
    method: "POST",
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
  return (await (await post("/api/find-bot", user, { question })).json()).bots;
}

// Cevap yazılırken onText metnin o ana kadarki bütün halini alır.
export async function ask(
  user: number,
  asked: { bot: number; question: string; earlier?: Earlier },
  onText: (text: string) => void,
  signal: AbortSignal,
): Promise<Answer> {
  const response = await post("/api/ask", user, asked, signal);
  for await (const line of lines(response.body!)) {
    if ("text" in line) onText(line.text);
    if ("error" in line) throw new Refused(line.error, line.places);
    if ("answer" in line) return line.answer;
  }
  throw new Refused(); // Bağlantı cevap bitmeden koptu.
}

type Line = { text: string } | { answer: Answer } | { error: string; places?: Place[] };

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
  return (await post("/api/source", user, { bot, ...cited })).json();
}

export async function setPinned(user: number, bot: number, pinned: boolean): Promise<void> {
  await checked(
    await fetch(`/bots/${bot}/pin`, {
      method: "POST",
      body: new URLSearchParams({ user: String(user), pinned: String(pinned) }),
    }),
  );
}
