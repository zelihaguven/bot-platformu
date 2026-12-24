// Sunucuyla konuşma. Alan adları docs/ekran-sunucu.md ile aynıdır.

import { fromServer } from "./texts";

export type User = { id: number; name: string; department: string | null; is_admin: boolean };

export type Bot = {
  id: number;
  name: string;
  icon: string;
  description: string;
  audience: string;
  department: string | null;
  company: boolean;
  editable: boolean;
  pinned: boolean;
  shared_by: string | null;
  unopened: boolean;
  uses_documents: boolean;
  documents: string[];
};

type Options = {
  icons: Record<string, string>;
  question_limit: number;
  name_limit: number;
  text_limit: number;
  description_limit: number;
  reason_limit: number;
  upload_kinds: string[];
  has_voice: boolean;
  has_photos: boolean;
  test_model: boolean;
};

export type Home = {
  side: { users: User[]; user: User | null; bots: Bot[]; waiting: number };
  departments: string[];
  options: Options;
};

export type Place = { title: string; place: string; chunk_id: number; quotes: string[] };

export type Answer = {
  kind: "answer" | "clarify" | "unclear" | "not_found" | "unreadable" | "general" | "about";
  text: string;
  sentences: { text: string; unconfirmed: boolean; from_picture: boolean }[];
  places: Place[];
  // Cevap bulunamadıysa bakılabilecek yakın yerler.
  nearby: Place[];
  understood: string;
  question: string;
  absent_codes: string[];
  // Selam ya da "hangi belgeler var?" cevabında botun belgeleri; eski kayıtlarda yoktur.
  documents?: string[];
  documents_withheld: boolean;
  speech: string[];
};

export type Earlier = { question: string; reply: string; clarifying: boolean };

export type Cited = { chunk: number; quotes: string[]; cited?: number };

export type Part = {
  title: string;
  place: string;
  passages: { heading: string; pieces: { text: string; marked: boolean }[] }[];
  rows: { number: number | null; names: string[]; values: string[]; marked: boolean }[];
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

export type Term = [term: string, equivalent: string];

export type BotText = { name: string; instructions: string; glossary: Term[]; icon: string; description: string };

export type Audience = { company: boolean; department: string | null };

export type OldInstructions = { id: number; instructions: string; replaced_at: string };

export type Visibility = "private" | "department" | "company";

export type Access = { visibility: Visibility; department: string | null };

export type BotDocument = Access & {
  id: number;
  title: string;
  readable: boolean;
  unread: string[];
  owned: boolean;
  managed: boolean;
  shared_with: number;
  bots: number;
};

export type Titled = [id: number, title: string];

export type Listing = {
  id: number;
  name: string;
  icon: string;
  description: string;
  submitter: string;
  submitted_at: string;
  state: "waiting" | "listed" | "rejected";
  rejection: string | null;
  mine: boolean;
  documents: string[];
  documents_withheld: number;
};

export type BotForm = {
  text: BotText;
  old_instructions: OldInstructions[];
  documents: BotDocument[];
  addable: Titled[];
  listings: Listing[];
};

export type Upload = { id: number; name: string; state: "waiting" | "reading" | "failed"; message: string };

export type SharePreview = { going: Titled[]; staying: Titled[]; opening: number[] };

export type Waiting = { listing: Listing; text: BotText; documents: (Access & { id: number; title: string })[] };

// message, sunucunun ekranda gösterilsin diye yazdığı cümledir; yoksa boştur.
export class Refused extends Error {
  constructor(
    message = "",
    readonly code = "",
    readonly places: Place[] = [],
  ) {
    super(fromServer(message));
  }
}

async function checked(response: Response): Promise<Response> {
  if (response.ok) return response;
  const body = await response.json().catch(() => null);
  throw new Refused(typeof body?.detail === "string" ? body.detail : "", body?.code);
}

async function send(
  method: "POST" | "PUT" | "DELETE",
  path: string,
  user: number,
  body?: object,
  signal?: AbortSignal,
): Promise<Response> {
  const sent = body && { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  return checked(await fetch(`${path}?user=${user}`, { method, signal, ...sent }));
}

async function read<T>(path: string, user: number, also: Record<string, string> = {}): Promise<T> {
  return (await checked(await fetch(`${path}?${new URLSearchParams({ user: String(user), ...also })}`))).json();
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

export const readBot = (user: number, bot: number) => read<BotForm>(`/api/bots/${bot}`, user);

async function created(response: Promise<Response>): Promise<number> {
  return (await (await response).json()).id;
}

export const createBot = (user: number, bot: BotText & Audience) => created(send("POST", "/api/bots", user, bot));

export const copyBot = (user: number, bot: number) => created(send("POST", `/api/bots/${bot}/copy`, user));

export async function saveBot(user: number, bot: number, text: BotText): Promise<void> {
  await send("PUT", `/api/bots/${bot}`, user, text);
}

export async function deleteBot(user: number, bot: number): Promise<void> {
  await send("DELETE", `/api/bots/${bot}`, user);
}

export const previewShare = (user: number, bot: number, to: number) =>
  read<SharePreview>(`/api/bots/${bot}/share`, user, { to: String(to) });

export async function shareBot(user: number, bot: number, to: number, documents: number[]): Promise<void> {
  await send("POST", `/api/bots/${bot}/share`, user, { to, documents });
}

export const readUploads = (user: number, bot: number) => read<Upload[]>(`/api/bots/${bot}/uploads`, user);

export async function uploadFiles(user: number, bot: number, files: File[], visibility: Visibility): Promise<Upload[]> {
  const body = new FormData();
  body.set("visibility", visibility);
  for (const file of files) body.append("files", file);
  const response = await fetch(`/api/bots/${bot}/uploads?user=${user}`, { method: "POST", body });
  return (await checked(response)).json();
}

export async function removeUpload(user: number, upload: number): Promise<void> {
  await send("DELETE", `/api/uploads/${upload}`, user);
}

export async function attachDocuments(user: number, bot: number, documents: number[]): Promise<void> {
  await send("POST", `/api/bots/${bot}/documents`, user, { documents });
}

export async function detachDocument(user: number, bot: number, document: number): Promise<void> {
  await send("DELETE", `/api/bots/${bot}/documents/${document}`, user);
}

export async function closeDocument(user: number, document: number): Promise<void> {
  await send("POST", `/api/documents/${document}/close`, user);
}

export async function deleteDocument(user: number, document: number): Promise<void> {
  await send("DELETE", `/api/documents/${document}`, user);
}

export const readMarket = (user: number) => read<Listing[]>("/api/marketplace", user);

export const readListing = (user: number, listing: number) => read<Listing>(`/api/marketplace/${listing}`, user);

export const readWaiting = (user: number) => read<Waiting[]>("/api/marketplace/waiting", user);

export async function submitBot(user: number, bot: number, description: string, documents: number[]): Promise<void> {
  await send("POST", `/api/bots/${bot}/submit`, user, { description, documents });
}

export const takeListing = (user: number, listing: number) =>
  created(send("POST", `/api/marketplace/${listing}/take`, user));

export async function approveListing(user: number, listing: number): Promise<void> {
  await send("POST", `/api/marketplace/${listing}/approve`, user);
}

export async function rejectListing(user: number, listing: number, reason: string): Promise<void> {
  await send("POST", `/api/marketplace/${listing}/reject`, user, { reason });
}

export async function removeListing(user: number, listing: number): Promise<void> {
  await send("DELETE", `/api/marketplace/${listing}`, user);
}
