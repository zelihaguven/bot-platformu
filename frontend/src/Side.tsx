import { useEffect, useRef } from "react";
import type { Bot } from "./api";
import { Line, Shape } from "./icons";
import { Link, useNav } from "./nav";
import { switchLanguage, t } from "./texts";

const PHONE = "(max-width: 720px)";

export function Side() {
  const { home, user, place, switchUser } = useNav();
  const { bots, users, waiting } = home.side;
  const botId = "bot" in place && place.at !== "company" ? place.bot : undefined;
  const inMarket = ["market", "waiting", "listing", "company"].includes(place.at);
  const panel = useRef<HTMLDivElement>(null);
  const close = () => panel.current?.hidePopover();

  // Telefon yan çevrilince panel yeniden sol sütun olur; açık kalırsa sayfanın üstünü örter.
  useEffect(() => {
    const phone = matchMedia(PHONE);
    phone.addEventListener("change", close);
    return () => phone.removeEventListener("change", close);
  }, []);

  // Başka ekrana geçince telefondaki panel kapanır.
  useEffect(close, [place]);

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
          <Link className="icon" to={{ at: "new" }} title={t.newBot} aria-label={t.newBot}>
            <Line name="plus" />
          </Link>
          <button className="icon shut" onClick={close} title={t.close} aria-label={t.close}>
            <Line name="close" />
          </button>
        </header>
        <nav aria-label={t.bots}>
          <div className="list">
            <Link to={{ at: "home" }} aria-current={place.at === "home" ? "page" : undefined}>
              <Line name="home" />
              {t.homeScreen}
            </Link>
            {groups.map(
              ([label, items]) =>
                items.length > 0 && (
                  <div key={label}>
                    {label === t.sharedWithYou && <h2>{label}</h2>}
                    <ul aria-label={label}>
                      {items.map((bot) => (
                        <li key={bot.id}>
                          <Link to={{ at: "talk", bot: bot.id }} aria-current={bot.id === botId ? "page" : undefined}>
                            <Shape name={bot.icon} />
                            <span>
                              {bot.name}
                              {bot.shared_by && <small>{bot.shared_by}</small>}
                            </span>
                            {bot.unopened && <New label={t.justArrived} />}
                            {bot.pinned && <Line name="pin" />}
                          </Link>
                        </li>
                      ))}
                    </ul>
                  </div>
                ),
            )}
          </div>
          <Link to={{ at: "market" }} aria-current={inMarket ? "page" : undefined}>
            <Line name="store" />
            <span>{t.marketplace}</span>
            {waiting > 0 && <em aria-label={t.waiting(waiting)}>{waiting}</em>}
          </Link>
        </nav>
        <div className="settings">
          <div className="who">
            <Line name="person" />
            <select
              aria-label={t.testUser}
              value={user.id}
              onChange={(event) => switchUser(Number(event.target.value))}
            >
              {users.map((item) => (
                <option key={item.id} value={item.id}>
                  {[item.name, item.department].filter(Boolean).join(", ")}
                </option>
              ))}
            </select>
            <Line name="down" />
          </div>
          <button
            className="icon"
            lang={t.otherLanguage.code}
            title={t.otherLanguage.name}
            aria-label={t.otherLanguage.name}
            onClick={switchLanguage}
          >
            {t.otherLanguage.code.toUpperCase()}
          </button>
        </div>
      </div>
    </>
  );
}

function New({ label }: { label: string }) {
  return <i className="new" role="img" aria-label={label} />;
}
