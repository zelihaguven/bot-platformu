import { useCallback, useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { addressOf, type Place, readAddress } from "./address";
import { type Bot, type Home, readHome } from "./api";
import { BotScreen, NewBotScreen } from "./BotScreen";
import { forgetOtherBots } from "./chats";
import { HomeScreen } from "./HomeScreen";
import { CompanyOffer, ListingOffer, MarketScreen } from "./MarketScreen";
import { type Carried, NavContext } from "./nav";
import { Notice } from "./parts";
import { ShareScreen } from "./ShareScreen";
import { Side } from "./Side";
import { SubmitScreen } from "./SubmitScreen";
import { Talk } from "./Talk";
import { t } from "./texts";
import { WaitingScreen } from "./WaitingScreen";

type View = { home: Home; place: Place; carried?: Carried; key: number };

let shownViews = 0;

// Soru kutusu ana ekrandan sohbetteki yerine kayar (style.css, view-transition-name). Kutusu
// olmayan ekranlar geçişsiz açılır; yoksa iki ekran bir an üst üste görünür.
function withTransition(to: Place, change: () => void): void {
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const slides = document.getElementById("ask-place") && ["home", "talk"].includes(to.at);
  if (still || !slides || !document.startViewTransition) change();
  else document.startViewTransition(() => flushSync(change));
}

export function App() {
  const [view, setView] = useState<View>();
  const [failed, setFailed] = useState(false);
  const asked = useRef(0);

  const show = useCallback(async (userId: number | undefined, place: Place, carried?: Carried) => {
    const mine = ++asked.current;
    try {
      const home = await readHome(userId, "bot" in place ? place.bot : undefined);
      if (mine !== asked.current) return; // Beklerken başka ekrana geçildi.
      withTransition(place, () => setView({ home, place, carried, key: ++shownViews }));
      const { user, bots } = home.side;
      if (user)
        forgetOtherBots(
          user.id,
          bots.map((item) => item.id),
        );
    } catch {
      if (mine === asked.current) setFailed(true);
    }
  }, []);

  useEffect(() => {
    const showAddress = () => {
      const { user, place } = readAddress(location);
      void show(user, place);
    };
    showAddress();
    addEventListener("popstate", showAddress);
    return () => removeEventListener("popstate", showAddress);
  }, [show]);

  if (failed) return <Notice>{t.notOpened}</Notice>;
  if (!view) return null;
  const { home, place, carried, key } = view;
  const { user, bots } = home.side;
  if (!user) {
    return (
      <Notice>
        <h1>{t.noUsers}</h1>
        {t.loadExamples} <code>python -m bot.demo</code>
      </Notice>
    );
  }
  const bot = "bot" in place ? bots.find((item) => item.id === place.bot) : undefined;
  document.title = [titleOf(place, bot), t.platform].filter(Boolean).join(" · ");

  function open(userId: number, to: Place, carry?: Carried) {
    history.pushState(null, "", addressOf(userId, to));
    void show(userId, to, carry);
  }
  const nav = {
    home,
    user,
    place,
    go: (to: Place, carry?: Carried) => open(user.id, to, carry),
    switchUser: (userId: number) => open(userId, { at: "home" }),
    refresh: async () => {
      const fresh = await readHome(user.id);
      setView((current) => (current?.key === key ? { ...current, home: fresh } : current));
    },
  };

  return (
    <NavContext value={nav}>
      <Side />
      <Screen key={key} place={place} bot={bot} carried={carried} />
    </NavContext>
  );
}

function Screen({ place, bot, carried }: { place: Place; bot?: Bot; carried?: Carried }) {
  switch (place.at) {
    case "home":
      return <HomeScreen carried={carried} />;
    case "new":
      return <NewBotScreen />;
    case "market":
      return <MarketScreen />;
    case "waiting":
      return <WaitingScreen />;
    case "listing":
      return <ListingOffer id={place.listing} />;
  }
  if (!bot) return <Notice>{t.botClosed}</Notice>;
  switch (place.at) {
    case "talk":
      return <Talk bot={bot} carried={carried} />;
    case "edit":
      return <BotScreen bot={bot} copied={place.copied} />;
    case "share":
      return <ShareScreen bot={bot} />;
    case "submit":
      return <SubmitScreen bot={bot} />;
    case "company":
      return <CompanyOffer bot={bot} />;
  }
}

function titleOf(place: Place, bot?: Bot): string | undefined {
  if (place.at === "new") return t.newBot;
  if (place.at === "waiting") return t.waitingTitle;
  if (place.at === "market" || place.at === "listing") return t.marketplace;
  return bot?.name;
}
