import { type FormEvent, useState } from "react";
import type { Audience, BotText, OldInstructions, Term } from "./api";
import { Shape } from "./icons";
import { useNav } from "./nav";
import { Problem, useAction } from "./parts";
import { t, fromServer } from "./texts";

type Props = {
  text: BotText;
  old?: OldInstructions[];
  isNew?: boolean;
  onSave: (text: BotText, audience: Audience) => Promise<void>;
};

const isEmpty = ([term, equivalent]: Term) => !term.trim() && !equivalent.trim();

export function BotFields({ text: saved, old = [], isNew, onSave }: Props) {
  const { home, user } = useNav();
  const { icons, name_limit, text_limit, description_limit } = home.options;
  const [text, setText] = useState(saved);
  const [audience, setAudience] = useState<Audience>({ company: false, department: null });
  const [done, setDone] = useState(false);
  const { busy, error, run } = useAction();

  const change = (news: Partial<BotText>) => {
    setDone(false);
    setText((all) => ({ ...all, ...news }));
  };

  function submit(event: FormEvent) {
    event.preventDefault();
    void run(async () => {
      await onSave({ ...text, glossary: text.glossary.filter((term) => !isEmpty(term)) }, audience);
      setDone(true);
    });
  }

  return (
    <form className="fields" onSubmit={submit}>
      <label htmlFor="name">{t.botName}</label>
      <input
        id="name"
        maxLength={name_limit}
        required
        value={text.name}
        onChange={(event) => change({ name: event.target.value })}
      />

      <fieldset className="shapes">
        <legend>{t.icon}</legend>
        {Object.entries(icons).map(([icon, label]) => (
          <label key={icon} title={fromServer(label)}>
            <input
              type="radio"
              name="icon"
              aria-label={fromServer(label)}
              checked={icon === text.icon}
              onChange={() => change({ icon })}
            />
            <Shape name={icon} />
          </label>
        ))}
      </fieldset>

      <label htmlFor="description">
        {t.whatIsItFor} <span className="note">{t.optional}</span>
      </label>
      <input
        id="description"
        maxLength={description_limit}
        value={text.description}
        onChange={(event) => change({ description: event.target.value })}
      />

      <label htmlFor="instructions">{t.instructions}</label>
      <textarea
        id="instructions"
        rows={5}
        maxLength={text_limit}
        required
        placeholder={t.instructionsExample}
        value={text.instructions}
        onChange={(event) => change({ instructions: event.target.value })}
      />
      {old.length > 0 && (
        <details className="old">
          <summary>{t.oldInstructions}</summary>
          {old.map((version) => (
            <div key={version.id}>
              <p>{version.instructions}</p>
              <p className="note">
                {t.until(version.replaced_at)} ·{" "}
                <button
                  type="button"
                  className="elsewhere"
                  onClick={() => {
                    change({ instructions: version.instructions });
                    document.getElementById("instructions")?.focus();
                  }}
                >
                  {t.bringBack}
                </button>
              </p>
            </div>
          ))}
        </details>
      )}

      <Glossary terms={text.glossary} limit={name_limit} onChange={(glossary) => change({ glossary })} />

      {isNew && user.is_admin && <AudienceChoice audience={audience} onChange={setAudience} />}

      <Problem text={error} />
      <div className="row">
        <button className="main" disabled={busy}>
          {isNew ? t.build : t.save}
        </button>
        <span className="note" role="status">
          {done && t.saved}
        </span>
      </div>
      {isNew && <p className="note">{t.documentsLater}</p>}
    </form>
  );
}

// Sonda hep boş bir satır durur; yazılınca altına yenisi gelir. Boş satır kaydedilmez.
function Glossary({ terms, limit, onChange }: { terms: Term[]; limit: number; onChange: (terms: Term[]) => void }) {
  const [opened] = useState(terms.length > 0);
  const last = terms.at(-1);
  const rows: Term[] = last && isEmpty(last) ? terms : [...terms, ["", ""]];
  const write = (at: number, term: Term) => onChange(rows.map((row, index) => (index === at ? term : row)));
  return (
    <details className="glossary" open={opened}>
      <summary>
        {t.glossary} <span className="note">{t.optional}</span>
      </summary>
      {rows.map(([term, equivalent], at) => (
        <div className="row" key={at}>
          <input
            aria-label={t.term}
            placeholder={at === 0 ? t.termExample : ""}
            maxLength={limit}
            value={term}
            onChange={(event) => write(at, [event.target.value, equivalent])}
          />
          <input
            aria-label={t.equivalent}
            placeholder={at === 0 ? t.equivalentExample : ""}
            maxLength={limit}
            value={equivalent}
            onChange={(event) => write(at, [term, event.target.value])}
          />
        </div>
      ))}
    </details>
  );
}

function AudienceChoice({ audience, onChange }: { audience: Audience; onChange: (audience: Audience) => void }) {
  const { home } = useNav();
  return (
    <fieldset>
      <legend>{t.whoUsesIt}</legend>
      <label>
        <input
          type="radio"
          name="company"
          checked={!audience.company}
          onChange={() => onChange({ company: false, department: null })}
        />{" "}
        {t.onlyMe}
      </label>
      <label>
        <input
          type="radio"
          name="company"
          checked={audience.company}
          onChange={() => onChange({ company: true, department: null })}
        />{" "}
        {t.asCompanyBot}
      </label>
      {audience.company && (
        <select
          aria-label={t.companyBotUsers}
          value={audience.department ?? ""}
          onChange={(event) => onChange({ company: true, department: event.target.value || null })}
        >
          <option value="">{t.everyone}</option>
          {home.departments.map((name) => (
            <option key={name}>{name}</option>
          ))}
        </select>
      )}
    </fieldset>
  );
}
