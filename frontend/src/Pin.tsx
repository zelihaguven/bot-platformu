import { type Bot, setPinned } from "./api";
import { Line } from "./icons";
import { useNav } from "./nav";
import { t } from "./texts";

export function Pin({ bot }: { bot: Bot }) {
  const { user, refresh } = useNav();
  return (
    <div className="pin">
      <button
        className="icon"
        aria-pressed={bot.pinned}
        title={bot.pinned ? t.unpin : t.pin}
        aria-label={t.pinBot(bot.name)}
        onClick={() => setPinned(user.id, bot.id, !bot.pinned).then(refresh)}
      >
        <Line name="pin" />
      </button>
    </div>
  );
}
