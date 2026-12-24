import { useEffect, useRef, useState } from "react";
import type { Carried } from "./App";
import { onPlainClick, talkAddress } from "./address";
import { type Bot, findBots, type Home } from "./api";
import { AskBox } from "./AskBox";
import { Shape } from "./icons";
import { Media, Tell, type Told } from "./Media";
import { type OnPin, Pin } from "./Pin";
import { t } from "./texts";
import { useConversation } from "./useConversation";

// Seçim beklenirken listede yalnız bu botlar durur, basılan bota soru da gider.
type Choice = { text: string; bots: number[]; talking?: boolean };

type Props = {
  home: Home;
  carried?: Carried;
  onPin: OnPin;
  onTalk: (bot: number, carried?: Carried) => void;
};

export function HomeScreen({ home, carried, onPin, onTalk }: Props) {
  const { user, bots } = home.side;
  const everyBot = bots.map((bot) => bot.id);
  const [text, setText] = useState(carried?.question ?? "");
  const [told, setTold] = useState<Told>();
  const [busy, setBusy] = useState(false);
  const [choice, setChoice] = useState<Choice | undefined>(
    carried && { text: t.whichBot, bots: everyBot.filter((id) => id !== carried.notThis) },
  );
  const box = useRef<HTMLTextAreaElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const conversation = useConversation(bots[0]?.icon ?? "", {
    ask: async (question) => {
      setText(question);
      await find(question, true);
      conversation.end();
      return [];
    },
    onEnd: (failure) => setTold(failure ? { text: failure } : undefined),
  });

  // Seçim gelince ilk bot odaklanır: Enter yeter.
  const talkingNow = !!conversation.panel;
  useEffect(() => {
    if (talkingNow) return;
    if (choice) list.current?.querySelector("a")?.focus();
    else box.current?.focus();
  }, [choice, talkingNow]);

  // Soru, belgesi uyan botun sohbetinde sorulur. Birkaç bot uyuyorsa kişi seçer.
  async function find(question: string, talking = false) {
    if (!user) return;
    setBusy(true);
    setTold({ text: t.lookingForBot, hint: true });
    let fitting: number[] = [];
    let message = t.noneFits;
    try {
      fitting = await findBots(user.id, question);
      if (fitting.length > 1) message = t.severalFit(fitting.length);
    } catch {
      message = t.searchFailed;
    }
    setTold(undefined);
    setBusy(false);
    const [only, another] = fitting;
    if (only && !another) return onTalk(only, { question, talking });
    setChoice({ text: message, bots: fitting.length ? fitting : everyBot, talking });
  }

  function open(bot: number) {
    const question = text.trim();
    onTalk(bot, choice && question ? { question, talking: choice.talking } : undefined);
  }

  const shown = choice ? choice.bots.flatMap((id) => bots.find((bot) => bot.id === id) ?? []) : bots;

  return (
    <main className="panel">
      <div className="home">
        {bots.length > 0 && user ? (
          <>
            <h1>{t.whatDoYouNeed}</h1>
            <div id="ask-place">
              {conversation.panel ?? (
                <AskBox
                  text={text}
                  onText={setText}
                  onAsk={find}
                  limit={home.options.question_limit}
                  placeholder={t.yourQuestion}
                  box={box}
                  busy={busy}
                >
                  <Media
                    home={home}
                    box={box}
                    onText={setText}
                    onTell={setTold}
                    onConverse={() => conversation.start()}
                  />
                  <Tell told={told} />
                </AskBox>
              )}
            </div>
            {home.options.test_model && !choice && <p className="note">{t.testModel}</p>}
            <p id="choice" role="status">
              {choice?.text}
            </p>
            <ul className="bots" ref={list}>
              {shown.map((bot) => (
                <li key={bot.id}>
                  <a href={talkAddress(user.id, bot.id)} onClick={onPlainClick(() => open(bot.id))}>
                    <Shape name={bot.icon} />
                    <b>{bot.name}</b>
                    <span>{documentsOf(bot)}</span>
                    <span className="audience">{bot.audience}</span>
                  </a>
                  <Pin bot={bot} onPin={onPin} />
                </li>
              ))}
            </ul>
          </>
        ) : user ? (
          <>
            <h1>{t.noBots}</h1>
            <p>
              <a href={`/bots/new?user=${user.id}`}>{t.buildBot}</a>
            </p>
          </>
        ) : (
          <>
            <h1>{t.noUsers}</h1>
            <p>
              {t.loadExamples} <code>python -m bot.demo</code>
            </p>
          </>
        )}
      </div>
    </main>
  );
}

function documentsOf(bot: Bot): string {
  if (!bot.uses_documents) return t.noDocuments;
  return bot.documents.join(", ") || t.noVisibleDocument;
}
