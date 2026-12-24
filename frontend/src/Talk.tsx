import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import type { Carried } from "./App";
import { ask, type Bot, type Cited, type Earlier, type Home, Refused, type User } from "./api";
import { AskBox } from "./AskBox";
import { forgetChat, savedTurns, saveTurn } from "./chats";
import { Line, Shape } from "./icons";
import { Media, Tell, type Told } from "./Media";
import { type OnPin, Pin } from "./Pin";
import { Reply, type Turn } from "./Reply";
import { SourcePanel } from "./SourcePanel";
import { t } from "./texts";
import { useConversation } from "./useConversation";

const NEAR_END_PX = 80;

type Props = {
  home: Home;
  user: User;
  bot: Bot;
  carried?: Carried;
  onPin: OnPin;
  onElsewhere: (user: number, carried: Carried) => void;
};

export function Talk({ home, user, bot, carried, onPin, onElsewhere }: Props) {
  const limit = home.options.question_limit;
  const [turns, setTurns] = useState<Turn[]>(() =>
    savedTurns(user.id, bot.id).map((turn, id) => ({ ...turn, id, restored: true })),
  );
  const [text, setText] = useState("");
  const [told, setTold] = useState<Told>();
  const [source, setSource] = useState<{ key: string; cited: Cited }>();
  const waiting = useRef<AbortController>(undefined);
  const nextId = useRef(turns.length);
  const box = useRef<HTMLTextAreaElement>(null);
  const forgetting = useRef<HTMLDialogElement>(null);

  const last = turns.at(-1);
  const busy = !!last && !last.answer && !last.failure && !last.stopped;
  const clarifies = last?.answer?.kind === "clarify" && !last.restored;

  const conversation = useConversation(bot.icon, {
    ask: async (question) => {
      // Bot bir şey sorduysa söylenen, o sorunun cevabıdır.
      const answer = await askBot(question, {
        clarifying: clarifies,
        routed: !!carried?.talking && turns.every((turn) => turn.restored),
      });
      return answer?.speech ?? [t.noAnswerSpoken];
    },
    onEnd: (failure) => setTold(failure ? { text: failure } : undefined),
  });
  const talkingNow = !!conversation.panel;

  // Sunucu konuşmayı kaydetmez: önceki soru ve cevap bu sayfadan gider.
  function earlierTurn(clarifying: boolean): Earlier | undefined {
    const answer = turns.findLast((turn) => !turn.restored && turn.answer && turn.answer.kind !== "unclear")?.answer;
    if (!answer) return undefined;
    return { question: answer.question.slice(0, limit), reply: answer.text.slice(0, limit), clarifying };
  }

  async function askBot(question: string, { clarifying = false, routed = false } = {}) {
    if (busy) return undefined;
    const id = nextId.current++;
    const change = (news: Partial<Turn>) =>
      setTurns((all) => all.map((turn) => (turn.id === id ? { ...turn, ...news } : turn)));
    const stop = new AbortController();
    waiting.current = stop;
    setTurns((all) => [...all, { id, question, routed }]);
    try {
      const asked = { bot: bot.id, question, earlier: earlierTurn(clarifying) };
      const answer = await ask(user.id, asked, (written) => change({ text: written }), stop.signal);
      if (stop.signal.aborted) return undefined;
      change({ answer });
      saveTurn(user.id, bot.id, { question, answer });
      return answer;
    } catch (error) {
      if (stop.signal.aborted) change({ stopped: true });
      else {
        const refused = error instanceof Refused ? error : new Refused();
        change({ failure: { text: refused.message || t.noAnswer, places: refused.places } });
      }
      return undefined;
    }
  }

  const askCarried = useRef(() => {
    if (!carried) return;
    if (carried.talking) conversation.start(carried.question);
    else void askBot(carried.question, { routed: true });
  });
  useEffect(() => {
    askCarried.current();
    return () => waiting.current?.abort();
  }, []);

  useEffect(() => {
    if (!busy && !talkingNow && !clarifies) box.current?.focus();
  }, [busy, talkingNow, clarifies]);

  // Kişi yukarıda okurken yeni yazı onu aşağı çekmez.
  const page = useRef<HTMLDivElement>(null);
  const atEnd = useRef(true);
  useLayoutEffect(() => {
    if (atEnd.current && page.current) page.current.scrollTop = page.current.scrollHeight;
  }, [turns]);

  const closeSource = useCallback(() => {
    setSource((open) => {
      const opener = document.querySelector<HTMLElement>(`[data-source="${open?.key}"]`);
      queueMicrotask(() => (opener ?? box.current)?.focus());
      return undefined;
    });
  }, []);

  function forget() {
    waiting.current?.abort();
    forgetChat(user.id, bot.id);
    setTurns([]);
    setSource(undefined);
    forgetting.current?.close();
    box.current?.focus();
  }

  return (
    <>
      <main className="panel">
        <header className="bar">
          <Shape name={bot.icon} />
          <h1>{bot.name}</h1>
          <span className="soft" title={bot.documents.join(", ")}>
            {aboutBot(bot)}
          </span>
          <div className="tools">
            {turns.length > 0 && (
              <button
                className="icon"
                title={t.forget}
                aria-label={t.forget}
                onClick={() => forgetting.current?.showModal()}
              >
                <Line name="trash" />
              </button>
            )}
            <Pin bot={bot} onPin={onPin} />
            {bot.company ? (
              <form action={`/bots/${bot.id}/copy`} method="post">
                <input type="hidden" name="user" value={user.id} />
                <button className="button" title={t.copyHint}>
                  {t.copyBot}
                </button>
              </form>
            ) : (
              <a className="button" href={`/bots/${bot.id}/share?user=${user.id}`}>
                {t.share}
              </a>
            )}
            {bot.editable && (
              <a className="icon" href={`/bots/${bot.id}?user=${user.id}`} title={t.editBot} aria-label={t.editBot}>
                <Line name="edit" />
              </a>
            )}
          </div>
        </header>
        <dialog ref={forgetting} aria-labelledby="forget-title">
          <h2 id="forget-title">{t.forgetTitle}</h2>
          <p>{t.forgetText}</p>
          <div className="choices">
            <button className="button" autoFocus onClick={() => forgetting.current?.close()}>
              {t.cancel}
            </button>
            <button className="button danger" onClick={forget}>
              {t.forgetYes}
            </button>
          </div>
        </dialog>
        <div
          id="turns"
          ref={page}
          aria-live="polite"
          aria-busy={busy}
          onScroll={({ currentTarget: at }) => {
            atEnd.current = at.scrollHeight - at.scrollTop - at.clientHeight < NEAR_END_PX;
          }}
        >
          {turns.map((turn) => (
            <article className="turn" key={turn.id}>
              <p className="question">{turn.question}</p>
              {turn.routed && home.side.bots.length > 1 && (
                <p className="soft routed">
                  {t.answering(bot.name)} ·{" "}
                  <button
                    className="elsewhere"
                    onClick={() => onElsewhere(user.id, { question: turn.question, notThis: bot.id })}
                  >
                    {t.askAnother}
                  </button>
                </p>
              )}
              <div className="reply">
                <Reply
                  turn={turn}
                  icon={bot.icon}
                  limit={limit}
                  open={source?.key}
                  onOpen={(key, cited) => setSource({ key, cited })}
                  onClarify={
                    turn === last && clarifies && !talkingNow
                      ? (reply) => {
                          atEnd.current = true;
                          void askBot(reply, { clarifying: true });
                        }
                      : undefined
                  }
                />
              </div>
            </article>
          ))}
        </div>
        <div className="foot">
          <div id="ask-place">
            {conversation.panel ?? (
              <AskBox
                text={text}
                onText={setText}
                onAsk={(question) => {
                  setText("");
                  setTold(undefined);
                  atEnd.current = true;
                  void askBot(question);
                }}
                limit={limit}
                placeholder={t.yourQuestion}
                box={box}
                busy={busy}
                onStop={() => waiting.current?.abort()}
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
          {home.options.test_model && <p className="note">{t.testModel}</p>}
        </div>
      </main>
      {source && (
        <SourcePanel key={source.key} user={user.id} bot={bot.id} cited={source.cited} onClose={closeSource} />
      )}
    </>
  );
}

function aboutBot(bot: Bot): string {
  const whose = bot.company ? t.companyBot : bot.shared_by && t.sharedBy(bot.shared_by);
  let documents = t.noDocuments;
  if (bot.uses_documents)
    documents = bot.documents.length ? t.documentCount(bot.documents.length) : t.noVisibleDocument;
  return whose ? `${whose}, ${documents.charAt(0).toLocaleLowerCase("tr")}${documents.slice(1)}` : documents;
}
