import type { Bot } from "./api";
import { Line } from "./icons";
import { t } from "./texts";

export type OnPin = (bot: number, pinned: boolean) => void;

export function Pin({ bot, onPin }: { bot: Bot; onPin: OnPin }) {
  return (
    <div className="pin">
      <button
        className="icon"
        aria-pressed={bot.pinned}
        title={bot.pinned ? t.unpin : t.pin}
        aria-label={t.pinBot(bot.name)}
        onClick={() => onPin(bot.id, !bot.pinned)}
      >
        <Line name="pin" />
      </button>
    </div>
  );
}
