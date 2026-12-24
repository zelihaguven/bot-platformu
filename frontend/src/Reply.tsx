import { useEffect, useRef, useState } from "react";
import type { Answer, Cited, Place } from "./api";
import { AskBox } from "./AskBox";
import { Line, Shape } from "./icons";
import { ReadAloud } from "./ReadAloud";
import { t, fromServer } from "./texts";
import { shortTitle } from "./titles";

export type Turn = {
  id: number;
  question: string;
  // Ana ekrandan gelen soru; altında cevaplayan bot ve "Başka bota sor" yazar.
  routed?: boolean;
  // Tarayıcıdan geri gelen tur yalnız gösterilir, yeni soruyla gitmez.
  restored?: boolean;
  // Cevap yazılırken metnin o ana kadarki hali.
  text?: string;
  answer?: Answer;
  stopped?: boolean;
  failure?: { text: string; places: Place[] };
};

type SourcesProps = {
  places: Place[];
  // Botun belgeleri; uzun ad bunlardan ayrılan yerinden başlar.
  titles: string[];
  open?: string;
  name: number;
  onOpen: (key: string, cited: Cited) => void;
};

type ReplyProps = Omit<SourcesProps, "places" | "name"> & {
  turn: Turn;
  icon: string;
  limit: number;
  // Ses varsa ve sesli konuşma sürmüyorsa cevabın yanında okuma düğmesi durur.
  readable: boolean;
  // Yalnız son tur netleştirme sorusuysa verilir.
  onClarify?: (reply: string) => void;
};

export function Reply({ turn, icon, limit, readable, onClarify, ...sources }: ReplyProps) {
  const { answer, failure, text, stopped } = turn;
  if (failure) {
    return (
      <div className="answer is-error">
        <p className="text">{failure.text}</p>
        {failure.places.length > 0 && <p className="soft">{t.nearest}</p>}
        <Sources places={failure.places} name={turn.id} {...sources} />
      </div>
    );
  }
  if (!answer) {
    return (
      <div className="answer">
        {text && <p className="text">{fromServer(text)}</p>}
        {stopped ? (
          <p className="soft">{t.stopped}</p>
        ) : (
          !text && (
            <p className="waiting" role="img" aria-label={t.thinking}>
              <Shape name={icon} />
            </p>
          )
        )}
      </div>
    );
  }
  const unsure = answer.sentences.some((sentence) => sentence.unconfirmed);
  return (
    <div className="answer">
      {answer.understood && <p className="soft">{t.understood(answer.understood)}</p>}
      <p className="text">
        {unsure
          ? answer.sentences.map((sentence, index) => (
              <span key={index}>
                <span className={sentence.unconfirmed ? "unsure" : undefined}>{sentence.text}</span>{" "}
              </span>
            ))
          : fromServer(answer.text)}
      </p>
      {answer.documents && <Known titles={answer.documents} />}
      {unsure ? (
        <p className="unread">{t.unconfirmed}</p>
      ) : (
        answer.sentences.some((sentence) => sentence.from_picture) && <p className="soft">{t.fromPicture}</p>
      )}
      {answer.kind === "general" && <p className="soft">{t.generalKnowledge}</p>}
      {onClarify && <Clarify limit={limit} onAsk={onClarify} />}
      {answer.documents_withheld && <p className="soft">{t.withheld}</p>}
      {answer.absent_codes.length > 0 && <p className="unread">{t.absentCodes(answer.absent_codes.join(", "))}</p>}
      {answer.nearby.length > 0 && <p className="soft">{t.nearest}</p>}
      <Sources places={answer.places.length ? answer.places : answer.nearby} name={turn.id} {...sources} />
      {readable && <ReadAloud texts={answer.speech.map(fromServer)} />}
    </div>
  );
}

const SHOWN_TITLES = 8;

function Known({ titles }: { titles: string[] }) {
  const list = (some: string[]) => (
    <ul className="known">
      {some.map((title) => (
        <li key={title}>{title}</li>
      ))}
    </ul>
  );
  const rest = titles.slice(SHOWN_TITLES);
  return (
    <>
      {titles.length > 0 && list(titles.slice(0, SHOWN_TITLES))}
      {rest.length > 0 && (
        <details>
          <summary className="soft">{t.moreDocuments(rest.length)}</summary>
          {list(rest)}
        </details>
      )}
    </>
  );
}

function Clarify({ limit, onAsk }: { limit: number; onAsk: (reply: string) => void }) {
  const [text, setText] = useState("");
  const box = useRef<HTMLTextAreaElement>(null);
  useEffect(() => box.current?.focus(), []);
  return <AskBox text={text} onText={setText} onAsk={onAsk} limit={limit} placeholder={t.yourReply} box={box} />;
}

function Sources({ places, titles, name, open, onOpen }: SourcesProps) {
  if (!places.length) return null;
  return (
    <ul className="sources" aria-label={t.sources}>
      {places.map((place, index) => {
        const key = `${name}-${index}`;
        return (
          <li key={key}>
            <button
              data-source={key}
              title={`${place.title}, ${fromServer(place.place)}`}
              aria-current={open === key ? "true" : undefined}
              onClick={() => onOpen(key, { chunk: place.chunk_id, quotes: place.quotes })}
            >
              <Line name="file" />
              <span className="title">{shortTitle(place.title, titles)}</span>{" "}
              <span className="place">{fromServer(place.place)}</span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}
