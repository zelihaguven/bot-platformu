import { useEffect, useRef } from "react";
import { homeAddress, onPlainClick, talkAddress } from "./address";
import type { Bot, Home } from "./api";
import { Line, Shape } from "./icons";
import { t } from "./texts";

const PHONE = "(max-width: 720px)";

type Props = {
  home: Home;
  botId?: number;
  onHome: (user: number) => void;
  onTalk: (bot: number) => void;
};

export function Side({ home, botId, onHome, onTalk }: Props) {
  const { user, bots, users, waiting } = home.side;
  const panel = useRef<HTMLDivElement>(null);
  const close = () => panel.current?.hidePopover();

  // Telefon yan çevrilince panel yeniden sol sütun olur; açık kalırsa sayfanın üstünü örter.
  useEffect(() => {
    const phone = matchMedia(PHONE);
    phone.addEventListener("change", close);
    return () => phone.removeEventListener("change", close);
  }, []);

  const rest = bots.filter((bot) => !bot.pinned);
  const groups: [string, Bot[]][] = [
    [t.pinnedBots, bots.filter((bot) => bot.pinned)],
    [t.otherBots, rest.filter((bot) => !bot.shared_by)],
    [t.sharedWithYou, rest.filter((bot) => bot.shared_by)],
  ];

  return (
    <>
      <button className="icon menu" popoverTarget="side" title={t.bots} aria-label={t.bots}>
        <Line name="menu" />
        {(waiting > 0 || bots.some((bot) => bot.unopened)) && <New label={t.somethingNew} />}
      </button>
      <div className="side" id="side" popover="auto" ref={panel}>
        <header>
          <b>{t.platform}</b>
          {user && (
            <a className="icon" href={`/bots/new?user=${user.id}`} title={t.newBot} aria-label={t.newBot}>
              <Line name="plus" />
            </a>
          )}
          <button className="icon shut" onClick={close} title={t.close} aria-label={t.close}>
            <Line name="close" />
          </button>
        </header>
        {user && (
          <nav aria-label={t.bots}>
            <div className="list">
              <a
                href={homeAddress(user.id)}
                aria-current={botId ? undefined : "page"}
                onClick={onPlainClick(() => {
                  close();
                  onHome(user.id);
                })}
              >
                <Line name="home" />
                {t.homeScreen}
              </a>
              {groups.map(
                ([label, items]) =>
                  items.length > 0 && (
                    <div key={label}>
                      {label === t.sharedWithYou && <h2>{label}</h2>}
                      <ul aria-label={label}>
                        {items.map((bot) => (
                          <li key={bot.id}>
                            <a
                              href={talkAddress(user.id, bot.id)}
                              aria-current={bot.id === botId ? "page" : undefined}
                              onClick={onPlainClick(() => {
                                close();
                                onTalk(bot.id);
                              })}
                            >
                              <Shape name={bot.icon} />
                              <span>
                                {bot.name}
                                {bot.shared_by && <small>{bot.shared_by}</small>}
                              </span>
                              {bot.unopened && <New label={t.justArrived} />}
                              {bot.pinned && <Line name="pin" />}
                            </a>
                          </li>
                        ))}
                      </ul>
                    </div>
                  ),
              )}
            </div>
            <a href={`/marketplace?user=${user.id}`}>
              <Line name="store" />
              <span>{t.marketplace}</span>
              {waiting > 0 && <em aria-label={t.waiting(waiting)}>{waiting}</em>}
            </a>
          </nav>
        )}
        {user && (
          <div className="who">
            <Line name="person" />
            <select
              aria-label={t.testUser}
              value={user.id}
              onChange={(event) => {
                close();
                onHome(Number(event.target.value));
              }}
            >
              {users.map((item) => (
                <option key={item.id} value={item.id}>
                  {[item.name, item.department].filter(Boolean).join(", ")}
                </option>
              ))}
            </select>
            <Line name="down" />
          </div>
        )}
      </div>
    </>
  );
}

function New({ label }: { label: string }) {
  return <i className="new" role="img" aria-label={label} />;
}
