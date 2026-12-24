import { useEffect, useRef, useState } from "react";
import { Line } from "./icons";
import { t } from "./texts";
import { speak } from "./voice";

export function ReadAloud({ texts }: { texts: string[] }) {
  const [state, setState] = useState<"quiet" | "reading" | "failed">("quiet");
  const running = useRef<AbortController>(undefined);
  useEffect(() => () => running.current?.abort(), []);

  const reading = state === "reading";
  async function toggle() {
    if (reading) return running.current?.abort();
    const stop = new AbortController();
    running.current = stop;
    setState("reading");
    try {
      await speak(texts, stop.signal);
      setState("quiet");
    } catch {
      setState("failed");
    }
  }

  const label = reading ? t.stopReading : t.readAloud;
  return (
    <div className="read">
      <button className="icon" title={label} aria-label={label} onClick={() => void toggle()}>
        <Line name={reading ? "stop" : "volume"} />
      </button>
      {state === "failed" && <span role="alert">{t.voiceFailed}</span>}
    </div>
  );
}
