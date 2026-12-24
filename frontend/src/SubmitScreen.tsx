import { type FormEvent, useState } from "react";
import { type Bot, type BotForm, readBot, submitBot } from "./api";
import { Shape } from "./icons";
import { Link, useNav } from "./nav";
import { Notice, Problem, useAction, useLoaded } from "./parts";
import { t } from "./texts";

export function SubmitScreen({ bot }: { bot: Bot }) {
  const { user } = useNav();
  const { value: form, refusal } = useLoaded(() => readBot(user.id, bot.id));
  if (bot.company) return <Notice>{t.onlyOwnerSubmits}</Notice>;
  if (refusal) return <Notice>{refusal}</Notice>;
  return (
    <main className="panel">
      <header className="bar">
        <Shape name={bot.icon} />
        <h1>{bot.name}</h1>
        <div className="tools">
          <Link className="button" to={{ at: "edit", bot: bot.id }}>
            {t.backToBot}
          </Link>
        </div>
      </header>
      <div className="page">{form && <Submission bot={bot} form={form} />}</div>
    </main>
  );
}

function Submission({ bot, form }: { bot: Bot; form: BotForm }) {
  const { home, user, go } = useNav();
  const [description, setDescription] = useState(form.listings.at(-1)?.description ?? form.text.description);
  const [withDocuments, setWithDocuments] = useState<boolean>();
  const { busy, error, run } = useAction();

  function submit(event: FormEvent) {
    event.preventDefault();
    const going = withDocuments ? form.documents.map((document) => document.id) : [];
    void run(async () => {
      await submitBot(user.id, bot.id, description, going);
      go({ at: "edit", bot: bot.id });
    });
  }

  return (
    <form className="fields" onSubmit={submit}>
      <h2>{t.sureToSubmit(bot.name)}</h2>
      <p>{t.submitText}</p>
      <Problem text={error} />
      <label htmlFor="description">{t.whatIsThisFor}</label>
      <input
        id="description"
        maxLength={home.options.description_limit}
        required
        value={description}
        onChange={(event) => setDescription(event.target.value)}
      />
      {form.documents.length > 0 && (
        <fieldset>
          <legend>{t.documentsToo}</legend>
          <label>
            <input type="radio" name="with" required onChange={() => setWithDocuments(true)} /> {t.yesToAllowed}
          </label>
          <ul className="plain">
            {form.documents.map((document) => (
              <li key={document.id}>
                {document.title}{" "}
                <span>
                  {t.viewers(document)}
                  {document.visibility === "private" && !document.shared_with && t.goesToNobody}
                </span>
              </li>
            ))}
          </ul>
          <label>
            <input type="radio" name="with" required onChange={() => setWithDocuments(false)} /> {t.onlyInstructions}
          </label>
        </fieldset>
      )}
      <div>
        <button className="main" disabled={busy}>
          {t.sendForApproval}
        </button>
      </div>
    </form>
  );
}
