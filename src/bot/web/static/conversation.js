// Sesli konuşma: dinle, sor, cevabı oku, yeniden dinle. Bot konuşurken mikrofon dinlenmez;
// hoparlörün sesi yeni soru sanılmasın diye cevabı yalnız düğmeye basmak keser.

import { NoMicrophone, openMicrophone, speak, transcribe } from "./voice.js";

const LEVEL_GAIN = 7;
const LISTENING = "Dinliyorum";
const NOT_HEARD = "Anlayamadım, yeniden söyle";
const GOODBYE = /^(tamam|teşekkürler|teşekkür ederim)?\s*(kapat|kapatabilirsin|görüşürüz|hoşça kal)$/;

const isGoodbye = (text) => GOODBYE.test(text.toLocaleLowerCase("tr").replace(/[.,!?]/g, "").trim());

export class Conversation {
  #session = null;
  #tap = null;

  // ask(soru) cevap ekrana gelince okunacak cümleleri döndürür.
  constructor(section, ask, onEnd) {
    this.section = section;
    this.button = section.querySelector(".listener");
    this.status = section.querySelector("[role=status]");
    this.ask = ask;
    this.onEnd = onEnd;
    this.button.addEventListener("click", () => this.#tap?.abort());
    section.querySelector(".end").addEventListener("click", () => this.end());
  }

  get running() {
    return this.#session !== null;
  }

  end() {
    this.#session?.abort();
    this.#tap?.abort();
  }

  // İlk soru ana ekranda söylendiyse yeniden dinlenmez, onunla başlanır.
  async start(question = "") {
    if (this.running) return;
    const session = new AbortController();
    this.#session = session;
    this.section.hidden = false;
    this.#show("thinking", "Mikrofon açılıyor", "");
    let microphone;
    let failure = "";
    try {
      microphone = await openMicrophone();
      this.button.focus();
      let message = question ? await this.#answer(question, session.signal) : LISTENING;
      while (!session.signal.aborted) message = await this.#turn(microphone, session.signal, message);
    } catch (error) {
      if (!session.signal.aborted) failure = error instanceof NoMicrophone ? "Mikrofona izin verilmedi." : "Ses servisine ulaşılamadı.";
    }
    microphone?.close();
    this.#session = null;
    this.section.hidden = true;
    this.onEnd(failure);
  }

  // Bir soru ve cevabı. Sonraki dinlemede yazacak durumu döndürür.
  async #turn(microphone, session, message) {
    this.#show("listening", message, "Bitti, gönder");
    const finish = this.#nextTap();
    const audio = await microphone.listen({
      onLevel: (level) => this.button.style.setProperty("--level", Math.min(1, level * LEVEL_GAIN)),
      cancelled: session,
      finish,
    });
    if (!audio) return LISTENING;

    this.#show("thinking", "Bakıyorum", "");
    const question = await transcribe(audio);
    if (session.aborted) return LISTENING;
    if (!question) return NOT_HEARD;
    if (isGoodbye(question)) {
      this.end();
      return LISTENING;
    }
    return this.#answer(question, session);
  }

  async #answer(question, session) {
    this.#show("thinking", "Bakıyorum", "");
    const texts = await this.ask(question);
    if (session.aborted) return LISTENING;
    await speak(texts, this.#nextTap(), () => this.#show("speaking", "Durdurmak için dokun", "Okumayı durdur"));
    return LISTENING;
  }

  #nextTap() {
    this.#tap = new AbortController();
    return this.#tap.signal;
  }

  #show(state, text, action) {
    this.section.dataset.state = state;
    this.status.textContent = text;
    this.button.disabled = !action;
    this.button.setAttribute("aria-label", action || text);
    this.button.title = action;
  }
}
