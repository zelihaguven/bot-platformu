// Adreste yalnız kişi ve bot durur; soru adrese yazılmaz.

import type { MouseEvent } from "react";

export type Address = { user?: number; bot?: number };

export function readAddress(): Address {
  const asked = new URLSearchParams(location.search);
  return { user: Number(asked.get("user")) || undefined, bot: Number(asked.get("bot")) || undefined };
}

export const homeAddress = (user: number) => `/?user=${user}`;
export const talkAddress = (user: number, bot: number) => `/?user=${user}&bot=${bot}`;

// Düz tıklamayı sayfa yenilemeden karşılar; yeni sekmede açma tarayıcıya kalır.
export function onPlainClick(act: () => void) {
  return (event: MouseEvent) => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.button !== 0) return;
    event.preventDefault();
    act();
  };
}
