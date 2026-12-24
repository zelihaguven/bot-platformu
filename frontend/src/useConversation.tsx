import { useEffect, useRef, useState } from "react";
import { Conversation, type Phase } from "./conversation";
import { Line, Shape } from "./icons";
import { t } from "./texts";

const LEVEL_GAIN = 7;

type Listener = { ask: (question: string) => Promise<string[]>; onEnd: (failure: string) => void };

// Konuşma sürerken soru kutusunun yerine panel geçer.
export function useConversation(icon: string, listener: Listener) {
  const [phase, setPhase] = useState<Phase>();
  const running = useRef<Conversation>(undefined);
  const button = useRef<HTMLButtonElement>(null);
  const latest = useRef(listener);
  latest.current = listener;

  const end = () => running.current?.end();
  useEffect(() => end, []);
  useEffect(() => {
    if (!phase) return;
    const onKey = (event: KeyboardEvent) => event.key === "Escape" && !event.defaultPrevented && end();
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [phase]);
  const listening = phase?.state === "listening";
  useEffect(() => {
    if (listening) button.current?.focus();
  }, [listening]);

  function start(question?: string) {
    if (running.current) return;
    running.current = new Conversation({
      ask: (said) => latest.current.ask(said),
      onPhase: setPhase,
      onLevel: (level) => button.current?.style.setProperty("--level", String(Math.min(1, level * LEVEL_GAIN))),
      onEnd: (failure) => {
        running.current = undefined;
        setPhase(undefined);
        latest.current.onEnd(failure);
      },
    });
    void running.current.run(question);
  }

  const panel = phase && (
    <section id="conversation" aria-label={t.conversation} data-state={phase.state}>
      <button
        className="listener"
        ref={button}
        disabled={!phase.action}
        title={phase.action}
        aria-label={phase.action || phase.text}
        onClick={() => running.current?.tap()}
      >
        <Shape name={icon} />
      </button>
      <p role="status">{phase.text}</p>
      <button className="icon end" onClick={end} title={t.backToWriting} aria-label={t.endConversation}>
        <Line name="close" />
      </button>
    </section>
  );
  return { panel, start, end };
}
