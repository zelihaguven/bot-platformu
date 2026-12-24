// Soru kutusunun fotoğraf, dikte ve sesli konuşma düğmeleri.

import { type RefObject, useEffect, useRef, useState } from "react";
import type { Home } from "./api";
import { Line } from "./icons";
import { NotAPhoto, readPhoto } from "./photo";
import { t } from "./texts";
import { NoMicrophone, startDictation, transcribe } from "./voice";

export type Told = { text: string; hint?: boolean };

type Props = {
  home: Home;
  box: RefObject<HTMLTextAreaElement | null>;
  onText: (change: (text: string) => string) => void;
  onTell: (told?: Told) => void;
  onConverse: () => void;
};

export function Media({ home, box, onText, onTell, onConverse }: Props) {
  const [work, setWork] = useState<"photo" | "recording" | "transcribing">();
  const menu = useRef<HTMLDivElement>(null);
  const gallery = useRef<HTMLInputElement>(null);
  const stop = useRef<() => Promise<Blob>>(undefined);
  useEffect(() => () => void stop.current?.(), []);

  // Fotoğraftaki yazı da dikte gibi kutuya eklenir, gönderilmez: yanlış okunan değer düzeltilebilsin.
  async function addPhoto(file: File) {
    setWork("photo");
    onTell({ text: t.readingPhoto, hint: true });
    try {
      const writing = await readPhoto(file);
      if (!writing) onTell({ text: t.noWriting });
      else {
        const all = [box.current?.value.trim(), writing].filter(Boolean).join("\n");
        onText(() => all.slice(0, home.options.question_limit));
        onTell(
          all.length > home.options.question_limit ? { text: t.writingCut } : { text: t.checkWriting, hint: true },
        );
      }
    } catch (error) {
      onTell({ text: error instanceof NotAPhoto ? t.notAPhoto : t.photoFailed });
    }
    setWork(undefined);
    box.current?.focus();
  }

  async function finishDictation() {
    const recorded = stop.current;
    if (!recorded) return;
    stop.current = undefined;
    setWork("transcribing");
    try {
      const said = await transcribe(await recorded());
      if (said) onText((text) => [text.trim(), said].filter(Boolean).join(" ").slice(0, home.options.question_limit));
      else onTell({ text: t.notHeard });
    } catch {
      onTell({ text: t.notTranscribed });
    }
    setWork(undefined);
    box.current?.focus();
  }

  async function dictate() {
    if (stop.current) return finishDictation();
    onTell();
    try {
      stop.current = await startDictation(finishDictation);
      setWork("recording");
    } catch (error) {
      onTell({ text: error instanceof NoMicrophone ? t.noMicrophone : t.recordingFailed });
    }
  }

  const photoInput = (camera: boolean) => (
    <input
      type="file"
      accept="image/*"
      capture={camera ? "environment" : undefined}
      ref={camera ? undefined : gallery}
      onChange={(event) => {
        const file = event.target.files?.[0];
        event.target.value = ""; // Aynı fotoğraf yeniden seçilebilsin.
        menu.current?.hidePopover();
        if (file) void addPhoto(file);
      }}
    />
  );
  const voiceTitle = (title: string) => (home.options.has_voice ? title : t.voiceNeedsKey);

  return (
    <>
      <div className="voices">
        <button
          type="button"
          className="icon photo"
          disabled={!home.options.has_photos || !!work}
          title={home.options.has_photos ? t.addPhoto : t.photoNeedsKey}
          aria-label={t.photo}
          // Bilgisayarda "çek" de dosya penceresi açar; orada seçenek sorulmaz.
          onClick={() =>
            matchMedia("(pointer: coarse)").matches ? menu.current?.showPopover() : gallery.current?.click()
          }
        >
          <Line name="camera" />
        </button>
        <button
          type="button"
          className="icon dictate"
          disabled={!home.options.has_voice || work === "photo" || work === "transcribing"}
          title={voiceTitle(t.dictate)}
          aria-label={t.dictate}
          aria-pressed={work === "recording"}
          onClick={dictate}
        >
          <Line name="mic" />
        </button>
        <button
          type="button"
          className="converse"
          disabled={!home.options.has_voice || !!work}
          title={voiceTitle(t.converseHint)}
          onClick={onConverse}
        >
          <Line name="talk" />
          {t.converse}
        </button>
      </div>
      <div className="photos" popover="auto" ref={menu}>
        <label>
          {t.takePhoto}
          {photoInput(true)}
        </label>
        <label>
          {t.choosePhoto}
          {photoInput(false)}
        </label>
      </div>
    </>
  );
}

export function Tell({ told }: { told?: Told }) {
  if (!told) return null;
  return (
    <p className={told.hint ? "hint" : "problem"} role={told.hint ? "status" : "alert"}>
      {told.text}
    </p>
  );
}
