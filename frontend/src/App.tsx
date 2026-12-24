import { useCallback, useEffect, useState } from "react";
import { flushSync } from "react-dom";
import { type Address, homeAddress, readAddress, talkAddress } from "./address";
import { type Home, readHome, setPinned } from "./api";
import { forgetOtherBots } from "./chats";
import { HomeScreen } from "./HomeScreen";
import { Side } from "./Side";
import { Talk } from "./Talk";
import { t } from "./texts";

// Bir ekrandan ötekine taşınan soru. Ana ekrana dönerken notThis, az önce sorulan bottur.
export type Carried = { question: string; talking?: boolean; notThis?: number };

type View = { home: Home; botId?: number; carried?: Carried; key: number };

let shownViews = 0;

// Soru kutusu ana ekrandan sohbetteki yerine kayar (style.css, view-transition-name).
function withTransition(change: () => void): void {
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  // İlk açılışta kayacak bir kutu yoktur; geçiş yalnız boş yeşil sayfayı gösterirdi.
  if (still || !shownViews || !document.startViewTransition) change();
  else document.startViewTransition(() => flushSync(change));
}

export function App() {
  const [view, setView] = useState<View>();
  const [failed, setFailed] = useState(false);

  const show = useCallback(async ({ user, bot }: Address, carried?: Carried) => {
    try {
      const home = await readHome(user, bot);
      withTransition(() => setView({ home, botId: bot, carried, key: ++shownViews }));
      if (home.side.user)
        forgetOtherBots(
          home.side.user.id,
          home.side.bots.map((item) => item.id),
        );
    } catch {
      setFailed(true);
    }
  }, []);

  useEffect(() => {
    const showAddress = () => void show(readAddress());
    showAddress();
    addEventListener("popstate", showAddress);
    return () => removeEventListener("popstate", showAddress);
  }, [show]);

  if (failed) return <main className="panel notice">{t.notOpened}</main>;
  if (!view) return null;
  const { home, botId, carried, key } = view;
  const user = home.side.user;
  const bot = home.side.bots.find((item) => item.id === botId);
  document.title = bot ? `${bot.name} · ${t.platform}` : t.platform;

  function goHome(userId: number, carry?: Carried) {
    history.pushState(null, "", homeAddress(userId));
    void show({ user: userId }, carry);
  }
  function openTalk(chosen: number, carry?: Carried) {
    if (!user) return;
    history.pushState(null, "", talkAddress(user.id, chosen));
    void show({ user: user.id, bot: chosen }, carry);
  }
  async function pin(chosen: number, pinned: boolean) {
    if (!user) return;
    await setPinned(user.id, chosen, pinned);
    const fresh = await readHome(user.id);
    setView((current) => current && { ...current, home: fresh });
  }

  return (
    <>
      <Side home={home} botId={bot?.id} onHome={goHome} onTalk={openTalk} />
      {user && bot ? (
        <Talk key={key} home={home} user={user} bot={bot} carried={carried} onPin={pin} onElsewhere={goHome} />
      ) : (
        <HomeScreen key={key} home={home} carried={carried} onPin={pin} onTalk={openTalk} />
      )}
    </>
  );
}
