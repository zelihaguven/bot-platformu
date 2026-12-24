// Mikrofon, konuşmanın bittiğini anlama ve cevabı sırayla okuma. Ekranı bilmez.

import { t } from "./texts";

const TICK_MS = 50;
const MIN_THRESHOLD = 0.02;
const NOISE_FACTOR = 3;
const NOISE_RISE = 0.005;
const MIN_SPEECH_MS = 200;
const END_SILENCE_MS = 900;
const MAX_UTTERANCE_MS = 30_000;
const RESTART_MS = 15_000;
const DICTATION_LIMIT_MS = 60_000;

// Aynı anda tek ses çalar: yeni okuma ve açılan mikrofon öncekini susturur.
let playing = new AbortController();

export class NoMicrophone extends Error {}

async function openStream(options: MediaTrackConstraints | true): Promise<MediaStream> {
  playing.abort();
  try {
    return await navigator.mediaDevices.getUserMedia({ audio: options });
  } catch {
    throw new NoMicrophone();
  }
}

const closeStream = (stream: MediaStream) => stream.getTracks().forEach((track) => track.stop());

function record(stream: MediaStream): () => Promise<Blob> {
  const recorder = new MediaRecorder(stream);
  const parts: Blob[] = [];
  recorder.addEventListener("dataavailable", (event) => parts.push(event.data));
  const stopped = new Promise((resolve) => recorder.addEventListener("stop", resolve));
  recorder.start();
  return async () => {
    if (recorder.state !== "inactive") recorder.stop();
    await stopped;
    return new Blob(parts, { type: recorder.mimeType });
  };
}

export async function transcribe(audio: Blob): Promise<string> {
  // Tür açıkça verilir; kayıt form yerine olduğu gibi gider ve sunucuda diske düşmez.
  const response = await fetch(`/transcribe?language=${t.language}`, {
    method: "POST",
    headers: { "Content-Type": audio.type },
    body: audio,
  });
  if (!response.ok) throw new Error();
  return (await response.json()).text;
}

// Dönen işlev kaydı bitirir. Süre dolunca ya da mikrofon çıkarılınca onLimit çağrılır.
export async function startDictation(onLimit: () => void): Promise<() => Promise<Blob>> {
  const stream = await openStream(true);
  const stop = record(stream);
  const limit = setTimeout(onLimit, DICTATION_LIMIT_MS);
  stream.getTracks().forEach((track) => track.addEventListener("ended", onLimit));
  return async () => {
    clearTimeout(limit);
    const audio = await stop();
    closeStream(stream);
    return audio;
  };
}

// Gürültü, sözcük aralarındaki en alçak sestir: hemen düşer, yavaş yükselir. Böylece gürültülü
// yerde de, makine konuşma sırasında çalışmaya başlasa da sözün bittiği anlaşılır.
export class SpeechDetector {
  speech = 0;
  silence = 0;
  elapsed = 0;
  noise = Infinity;
  waited = 0;
  heard = false;

  // Uzun süre kimse konuşmadıysa kayıt baştan başlar; sessizlik servise gönderilmez.
  get idle() {
    return !this.heard && this.speech === 0 && this.waited >= RESTART_MS;
  }

  // Söz bitince true döner.
  step(level: number, ms: number): boolean {
    this.noise = level < this.noise ? level : this.noise + (level - this.noise) * NOISE_RISE;
    const loud = level > Math.max(MIN_THRESHOLD, this.noise * NOISE_FACTOR);
    if (!this.heard) {
      this.waited += ms;
      this.speech = loud ? this.speech + ms : 0;
      this.heard = this.speech >= MIN_SPEECH_MS;
      return false;
    }
    this.elapsed += ms;
    this.silence = loud ? 0 : this.silence + ms;
    return this.silence >= END_SILENCE_MS || this.elapsed >= MAX_UTTERANCE_MS;
  }
}

export type Microphone = Awaited<ReturnType<typeof openMicrophone>>;

export async function openMicrophone() {
  const stream = await openStream({ echoCancellation: true, noiseSuppression: true, autoGainControl: true });
  const context = new AudioContext();
  await context.resume();
  const analyser = context.createAnalyser();
  analyser.fftSize = 1024;
  context.createMediaStreamSource(stream).connect(analyser);
  const samples = new Float32Array(analyser.fftSize);
  const level = () => {
    analyser.getFloatTimeDomainData(samples);
    return Math.sqrt(samples.reduce((sum, value) => sum + value * value, 0) / samples.length);
  };
  return {
    // Bir söz bitince kaydını, iptal edilince null döndürür. finish ile sessizlik beklenmez.
    async listen(onLevel: (level: number) => void, cancelled: AbortSignal, finish: AbortSignal): Promise<Blob | null> {
      let detector = new SpeechDetector();
      let stop = record(stream);
      while (!cancelled.aborted) {
        await new Promise((resolve) => setTimeout(resolve, TICK_MS));
        const now = level();
        onLevel(now);
        const over = detector.step(now, TICK_MS);
        if (over || (finish.aborted && detector.heard)) return stop();
        if (finish.aborted) break;
        if (detector.idle) {
          await stop();
          detector = new SpeechDetector();
          stop = record(stream);
        }
      }
      await stop();
      return null;
    },
    close() {
      closeStream(stream);
      context.close();
    },
  };
}

async function fetchSpeech(text: string, signal: AbortSignal): Promise<Blob> {
  const response = await fetch("/speak", { method: "POST", body: new URLSearchParams({ text }), signal });
  if (!response.ok) throw new Error();
  return response.blob();
}

function play(blob: Blob, signal: AbortSignal): Promise<void> {
  const url = URL.createObjectURL(blob);
  const player = new Audio(url);
  return new Promise<void>((resolve, reject) => {
    signal.addEventListener("abort", () => {
      player.pause();
      resolve();
    });
    player.addEventListener("ended", () => resolve());
    player.addEventListener("error", reject);
    player.play().catch(reject);
  }).finally(() => URL.revokeObjectURL(url));
}

// Bütün cümleler aynı anda istenir, sırayla çalınır: ilki gelir gelmez okuma başlar.
export async function speak(texts: string[], stop: AbortSignal, onStart = () => {}): Promise<void> {
  playing.abort();
  playing = new AbortController();
  const signal = AbortSignal.any([stop, playing.signal]);
  const sounds = texts.map((text) => fetchSpeech(text, signal));
  sounds.forEach((sound) => sound.catch(() => {}));
  for (const sound of sounds) {
    const blob = await sound.catch((error) => {
      if (!signal.aborted) throw error;
    });
    if (signal.aborted || !blob) return;
    onStart();
    await play(blob, signal);
  }
}
