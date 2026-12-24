// Her ekranın bir adresi vardır; adreste yalnız numaralar durur, soru adrese yazılmaz.

export type Place =
  | { at: "home" | "new" | "market" | "waiting" }
  // copied: bot az önce kopya olarak alındı. Adrese yazılmaz.
  | { at: "talk" | "edit" | "share" | "submit" | "company"; bot: number; copied?: boolean }
  | { at: "listing"; listing: number };

const PATTERNS: [RegExp, (id: number) => Place][] = [
  [/^\/bots\/new$/, () => ({ at: "new" })],
  [/^\/bots\/(\d+)$/, (bot) => ({ at: "edit", bot })],
  [/^\/bots\/(\d+)\/share$/, (bot) => ({ at: "share", bot })],
  [/^\/marketplace$/, () => ({ at: "market" })],
  [/^\/marketplace\/waiting$/, () => ({ at: "waiting" })],
  [/^\/marketplace\/company\/(\d+)$/, (bot) => ({ at: "company", bot })],
  [/^\/marketplace\/submit\/(\d+)$/, (bot) => ({ at: "submit", bot })],
  [/^\/marketplace\/(\d+)$/, (listing) => ({ at: "listing", listing })],
];

export function readAddress({ pathname, search }: { pathname: string; search: string }): {
  user?: number;
  place: Place;
} {
  const asked = new URLSearchParams(search);
  const user = Number(asked.get("user")) || undefined;
  for (const [pattern, place] of PATTERNS) {
    const found = pattern.exec(pathname);
    if (found) return { user, place: place(Number(found[1])) };
  }
  const bot = Number(asked.get("bot"));
  return { user, place: bot ? { at: "talk", bot } : { at: "home" } };
}

function pathOf(place: Place): string {
  switch (place.at) {
    case "home":
    case "talk":
      return "/";
    case "new":
      return "/bots/new";
    case "edit":
      return `/bots/${place.bot}`;
    case "share":
      return `/bots/${place.bot}/share`;
    case "market":
      return "/marketplace";
    case "waiting":
      return "/marketplace/waiting";
    case "company":
      return `/marketplace/company/${place.bot}`;
    case "submit":
      return `/marketplace/submit/${place.bot}`;
    case "listing":
      return `/marketplace/${place.listing}`;
  }
}

export function addressOf(user: number, place: Place): string {
  return `${pathOf(place)}?user=${user}${place.at === "talk" ? `&bot=${place.bot}` : ""}`;
}
