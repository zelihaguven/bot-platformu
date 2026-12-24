import { type FormEvent, useState } from "react";
import { type Bot, previewShare, readBot, shareBot, type User } from "./api";
import { Shape } from "./icons";
import { Link, useNav } from "./nav";
import { Notice, Problem, useAction, useLoaded } from "./parts";
import { t } from "./texts";

export function ShareScreen({ bot }: { bot: Bot }) {
  const { home, user } = useNav();
  const [to, setTo] = useState<User>();
  const [shared, setShared] = useState<User>();
  if (bot.company) return <Notice>{t.onlyOwnerShares}</Notice>;

  const people = home.side.users.filter((person) => person.id !== user.id);
  return (
    <main className="panel">
      <header className="bar">
        <Shape name={bot.icon} />
        <h1>{bot.name}</h1>
        <div className="tools">
          <Link className="button" to={{ at: "talk", bot: bot.id }}>
            {t.backToBot}
          </Link>
        </div>
      </header>
      <div className="page">
        <div role="status">{shared && <p className="done">{t.sharedWith(bot.name, shared.name)}</p>}</div>
        {people.length > 0 ? (
          <div className="fields">
            <label htmlFor="to">{t.shareWithWhom}</label>
            <select
              id="to"
              value={to?.id ?? ""}
              onChange={(event) => {
                setShared(undefined);
                setTo(people.find((person) => person.id === Number(event.target.value)));
              }}
            >
              <option value="">{t.choosePerson}</option>
              {people.map((person) => (
                <option key={person.id} value={person.id}>
                  {[person.name, person.department].filter(Boolean).join(", ")}
                </option>
              ))}
            </select>
          </div>
        ) : (
          <p>{t.nobodyToShare}</p>
        )}
        {to && (
          <Sharing
            key={to.id}
            bot={bot}
            to={to}
            onShared={() => {
              setShared(to);
              setTo(undefined);
            }}
          />
        )}
      </div>
    </main>
  );
}

// Ne gideceği ve kime açılacağı görülmeden paylaşılmaz.
function Sharing({ bot, to, onShared }: { bot: Bot; to: User; onShared: () => void }) {
  const { user } = useNav();
  const [withDocuments, setWithDocuments] = useState<boolean>();
  const { busy, error, run } = useAction();
  const { value, refusal } = useLoaded(async () => {
    const [preview, form] = await Promise.all([previewShare(user.id, bot.id, to.id), readBot(user.id, bot.id)]);
    return { preview, documents: form.documents };
  });
  if (refusal) return <Problem text={refusal} />;
  if (!value) return null;
  const { preview, documents } = value;
  // Bu kişiye yeni açılacak belgeyi bugün kimlerin gördüğü yazılır.
  const newlyOpened = (id: number) => preview.opening.includes(id) && documents.find((item) => item.id === id);

  function submit(event: FormEvent) {
    event.preventDefault();
    const going = withDocuments ? preview.going.map(([id]) => id) : [];
    void run(async () => {
      await shareBot(user.id, bot.id, to.id, going);
      onShared();
    });
  }

  return (
    <form className="fields" onSubmit={submit}>
      <h2>{t.sureToShare(bot.name, to.name)}</h2>
      <p>{t.shareText(to.name)}</p>
      <Problem text={error} />
      {preview.going.length > 0 && (
        <fieldset>
          <legend>{t.documentsToo}</legend>
          <label>
            <input type="radio" name="with" required onChange={() => setWithDocuments(true)} /> {t.yesTheseDocuments}
          </label>
          <ul className="going">
            {preview.going.map(([id, title]) => {
              const document = newlyOpened(id);
              return (
                <li key={id}>
                  {title}
                  {document && <p className="unread">{t.willOpen(document, to.name)}</p>}
                </li>
              );
            })}
          </ul>
          <label>
            <input type="radio" name="with" required onChange={() => setWithDocuments(false)} /> {t.onlyInstructions}
          </label>
        </fieldset>
      )}
      {preview.staying.length > 0 && (
        <p className="note">{t.stayingDocuments(preview.staying.map(([, title]) => title).join(", "))}</p>
      )}
      <div>
        <button className="main" disabled={busy}>
          {t.share}
        </button>
      </div>
    </form>
  );
}
