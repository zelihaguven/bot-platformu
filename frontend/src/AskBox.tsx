import { type KeyboardEvent, type ReactNode, type Ref, useRef } from "react";
import { Line } from "./icons";
import { t } from "./texts";

type Props = {
  text: string;
  onText: (text: string) => void;
  onAsk: (question: string) => void;
  limit: number;
  placeholder: string;
  box?: Ref<HTMLTextAreaElement>;
  busy?: boolean;
  // Verilirse beklerken gönder düğmesinin yerini durdur alır.
  onStop?: () => void;
  // Fotoğraf ve ses düğmeleri ile kutunun altındaki satır.
  children?: ReactNode;
};

export function AskBox({ text, onText, onAsk, limit, placeholder, box, busy, onStop, children }: Props) {
  const form = useRef<HTMLFormElement>(null);

  function onKeyDown(event: KeyboardEvent) {
    if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    form.current?.requestSubmit();
  }

  return (
    <form
      className="ask"
      ref={form}
      onSubmit={(event) => {
        event.preventDefault();
        const question = text.trim();
        if (question && !busy) onAsk(question);
      }}
    >
      <textarea
        ref={box}
        rows={1}
        maxLength={limit}
        value={text}
        onChange={(event) => onText(event.target.value)}
        onKeyDown={onKeyDown}
        aria-label={placeholder}
        placeholder={placeholder}
      />
      {children}
      {busy && onStop ? (
        <button type="button" className="send" onClick={onStop} title={t.stop} aria-label={t.stop}>
          <Line name="stop" />
        </button>
      ) : (
        <button className="send" disabled={busy} title={t.send} aria-label={t.send}>
          <Line name="up" />
        </button>
      )}
    </form>
  );
}
