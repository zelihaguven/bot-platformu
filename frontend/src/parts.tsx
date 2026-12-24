// Birden çok ekranda geçen küçük parçalar.

import { type ReactNode, useCallback, useEffect, useId, useRef, useState } from "react";
import { Refused } from "./api";
import { t } from "./texts";

export function Notice({ children }: { children: ReactNode }) {
  return <main className="panel notice">{children}</main>;
}

const lower = (text: string) => text.toLocaleLowerCase(t.language);

// Aranan her kelime metnin bir yerinde geçiyor.
export const matches = (search: string, text: string) =>
  lower(search)
    .split(/\s+/)
    .every((word) => lower(text).includes(word));

const messageOf = (error: unknown) => (error instanceof Refused && error.message) || t.notDone;

// Ekran açılınca okunan veri. reload aynı şeyi yeniden okur; refusal okunamadıysa nedenidir.
export function useLoaded<T>(load: () => Promise<T>) {
  const [value, setValue] = useState<T>();
  const [refusal, setRefusal] = useState<string>();
  const latest = useRef(load);
  latest.current = load;
  const reload = useCallback(
    () => latest.current().then(setValue, (error: unknown) => setRefusal(messageOf(error))),
    [],
  );
  useEffect(() => void reload(), [reload]);
  return { value, refusal, reload };
}

// Düğmeye basınca yapılan iş: sürerken busy, olmazsa error nedenidir.
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function run(act: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await act();
    } catch (failure) {
      setError(messageOf(failure));
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, run };
}

export function Problem({ text }: { text: string }) {
  return (
    text && (
      <p className="errors" role="alert">
        {text}
      </p>
    )
  );
}

type ConfirmProps = {
  opener: ReactNode;
  className?: string;
  label?: string;
  title: string;
  yes: string;
  onYes: () => void;
  children: ReactNode;
};

// Geri alınmayan iş: düğme pencereyi açar, iş ancak pencerede onaylanınca yapılır.
export function Confirm({ opener, className = "quiet", label, title, yes, onYes, children }: ConfirmProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  return (
    <>
      <button
        type="button"
        className={className}
        title={label}
        aria-label={label}
        onClick={() => dialog.current?.showModal()}
      >
        {opener}
      </button>
      <dialog ref={dialog} aria-labelledby={titleId}>
        <h2 id={titleId}>{title}</h2>
        <p>{children}</p>
        <div className="choices">
          <button type="button" className="button" autoFocus onClick={() => dialog.current?.close()}>
            {t.cancel}
          </button>
          <button
            type="button"
            className="button danger"
            onClick={() => {
              dialog.current?.close();
              onYes();
            }}
          >
            {yes}
          </button>
        </div>
      </dialog>
    </>
  );
}
