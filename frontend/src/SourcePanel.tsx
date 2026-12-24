import { useEffect, useRef, useState } from "react";
import { type Cited, type Part, readSource, Refused } from "./api";
import { Line, type LineName } from "./icons";
import { t, fromServer } from "./texts";
import { shortTitle } from "./titles";

type Props = { user: number; bot: number; titles: string[]; cited: Cited; onClose: () => void };

export function SourcePanel({ user, bot, titles, cited, onClose }: Props) {
  // Önceki ve sonraki yere geçince de cevabın dayandığı parça ve alıntılar taşınır.
  const [asked, setAsked] = useState(cited);
  const [part, setPart] = useState<Part>();
  const [refusal, setRefusal] = useState<string>();
  const [showsText, setShowsText] = useState(false);
  const [zoomed, setZoomed] = useState(false);
  const paper = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let current = true;
    readSource(user, bot, asked).then(
      (read) => {
        if (!current) return;
        setPart(read);
        setZoomed(false);
      },
      (error) => current && setRefusal(error instanceof Refused ? error.message : ""),
    );
    return () => {
      current = false;
    };
  }, [user, bot, asked]);

  useEffect(() => {
    const mark = paper.current?.querySelector(":is(.sheet, .reading) :is(rect, mark, .marked)");
    if (mark) mark.scrollIntoView({ block: "center", inline: "start" });
    else paper.current?.scrollTo(0, 0);
  }, [part, showsText, zoomed]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || document.querySelector("dialog[open], :popover-open")) return;
      event.preventDefault();
      onClose();
    };
    // Sesli konuşma da Esc dinler; önce açık belge kapanır.
    addEventListener("keydown", onKey, { capture: true });
    return () => removeEventListener("keydown", onKey, { capture: true });
  }, [onClose]);

  // Eski cevabın belgesi kaldırılmış ya da kişiye kapanmış olabilir; sunucu nedenini yazar.
  if (refusal !== undefined) {
    return (
      <aside id="document" className="panel" aria-label={t.sourceDocument}>
        <header className="bar">
          <h2>{t.sourceNotOpened}</h2>
          <div className="tools">
            <button className="button" onClick={onClose}>
              {t.close}
            </button>
          </div>
        </header>
        <div className="answer is-error">
          <p className="text">{refusal}</p>
        </div>
      </aside>
    );
  }

  const go = (chunk: number | null | undefined, icon: LineName, label: string) => (
    <button
      className="icon"
      disabled={!chunk}
      title={label}
      aria-label={label}
      onClick={() => part && chunk && setAsked({ chunk, quotes: part.quotes, cited: part.cited })}
    >
      <Line name={icon} />
    </button>
  );
  const picture = part?.picture;
  const short = part && shortTitle(part.title, titles);
  return (
    <aside id="document" className="panel" aria-label={t.sourceDocument}>
      <header className="bar">
        <Line name="file" />
        <h2>{short}</h2>
        <div className="tools">
          {go(part?.previous, "left", t.previousPlace)}
          <span className="soft">{part && fromServer(part.place)}</span>
          {go(part?.next, "right", t.nextPlace)}
          {picture && (
            <button
              className="icon view"
              aria-pressed={showsText}
              title={t.readText}
              aria-label={t.readText}
              onClick={() => setShowsText(!showsText)}
            >
              <Line name="text" />
            </button>
          )}
          <button className="icon" onClick={onClose} title={`${t.close} (Esc)`} aria-label={t.closeSource}>
            <Line name="close" />
          </button>
        </div>
      </header>
      {short !== part?.title && <p className="soft full">{part?.title}</p>}
      <div className="paper" tabIndex={0} ref={paper}>
        {part && picture && !showsText && (
          <button className="sheet" aria-pressed={zoomed} aria-label={t.zoom} onClick={() => setZoomed(!zoomed)}>
            <img
              src={`/page-image?user=${user}&bot=${bot}&chunk=${part.chunk}`}
              width={Math.round(picture.width)}
              height={Math.round(picture.height)}
              alt={`${part.title}, ${fromServer(part.place)}`}
            />
            <svg viewBox="0 0 1 1" preserveAspectRatio="none" aria-hidden="true">
              {picture.marks.map(([x, y, width, height], index) => (
                <rect key={index} x={x} y={y} width={width} height={height} />
              ))}
            </svg>
          </button>
        )}
        {part && (!picture || showsText) && <Reading part={part} />}
      </div>
    </aside>
  );
}

function Reading({ part }: { part: Part }) {
  // Sütun adları aynı olan satırlar tek tabloda toplanır.
  const tables = Map.groupBy(part.rows, (row) => JSON.stringify(row.names));
  return (
    <div className="reading">
      {part.passages.map((passage, index) => (
        <div key={index}>
          {passage.heading && <h3>{passage.heading}</h3>}
          <p>{passage.pieces.map((piece, at) => (piece.marked ? <mark key={at}>{piece.text}</mark> : piece.text))}</p>
        </div>
      ))}
      {[...tables].map(([names, rows]) => (
        <table key={names}>
          <thead>
            <tr>
              {rows[0]?.number && <th>{t.row}</th>}
              {rows[0]?.names.map((name, index) => (
                <th key={index}>{name}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, at) => (
              <tr key={at} className={row.marked ? "marked" : undefined}>
                {row.number && <td>{row.number}</td>}
                {row.values.map((value, index) => (
                  <td key={index}>{value}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      ))}
    </div>
  );
}
