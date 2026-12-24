// Sesli konuşma: dinle, sor, cevabı oku, yeniden dinle. Bot konuşurken mikrofon dinlenmez;
// hoparlörün sesi yeni soru sanılmasın diye cevabı yalnız düğmeye basmak keser.

import { t } from "./texts";
import { type Microphone, NoMicrophone, openMicrophone, speak, transcribe } from "./voice";

const GOODBYE = /^(tamam|teşekkürler|teşekkür ederim)?\s*(kapat|kapatabilirsin|görüşürüz|hoşça kal)$/;

const isGoodbye = (text: string) =>
  GOODBYE.test(
    text
      .toLocaleLowerCase("tr")
      .replace(/[.,!?]/g, "")
      .trim(),
  );

// action boşsa düğmeye basılmaz.
export type Phase = { state: "thinking" | "listening" | "speaking"; text: string; action: string };

type Listener = {
  // Cevap ekrana gelince okunacak cümleleri döndürür.
  ask: (question: string) => Promise<string[]>;
  onPhase: (phase: Phase) => void;
  onLevel: (level: number) => void;
  onEnd: (failure: string) => void;
};

export class Conversation {
  #session = new AbortController();
  #tap = new AbortController();
  #on: Listener;

  constructor(listener: Listener) {
    this.#on = listener;
  }

  tap(): void {
    this.#tap.abort();
  }

  end(): void {
    this.#session.abort();
    this.#tap.abort();
  }

  // İlk soru ana ekranda söylendiyse yeniden dinlenmez, onunla başlanır.
  async run(question = ""): Promise<void> {
    const session = this.#session.signal;
    this.#show("thinking", t.openingMicrophone);
    let microphone: Microphone | undefined;
    let failure = "";
    try {
      microphone = await openMicrophone();
      let message = question ? await this.#answer(question, session) : t.listening;
      while (!session.aborted) message = await this.#turn(microphone, session, message);
    } catch (error) {
      if (!session.aborted) failure = error instanceof NoMicrophone ? t.noMicrophone : t.voiceFailed;
    }
    microphone?.close();
    this.#on.onEnd(failure);
  }

  // Bir soru ve cevabı. Sonraki dinlemede yazacak durumu döndürür.
  async #turn(microphone: Microphone, session: AbortSignal, message: string): Promise<string> {
    this.#show("listening", message, t.sendSpeech);
    const audio = await microphone.listen(this.#on.onLevel, session, this.#nextTap());
    if (!audio) return t.listening;

    this.#show("thinking", t.looking);
    const question = await transcribe(audio);
    if (session.aborted) return t.listening;
    if (!question) return t.sayAgain;
    if (isGoodbye(question)) {
      this.end();
      return t.listening;
    }
    return this.#answer(question, session);
  }

  async #answer(question: string, session: AbortSignal): Promise<string> {
    this.#show("thinking", t.looking);
    const texts = await this.#on.ask(question);
    if (session.aborted) return t.listening;
    await speak(texts, this.#nextTap(), () => this.#show("speaking", t.touchToStop, t.stopReading));
    return t.listening;
  }

  #nextTap(): AbortSignal {
    this.#tap = new AbortController();
    if (this.#session.signal.aborted) this.#tap.abort();
    return this.#tap.signal;
  }

  #show(state: Phase["state"], text: string, action = ""): void {
    this.#on.onPhase({ state, text, action });
  }
}
