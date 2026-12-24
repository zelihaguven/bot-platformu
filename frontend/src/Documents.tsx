import { type FormEvent, useEffect, useRef, useState } from "react";
import {
  attachDocuments,
  type Bot,
  type BotDocument,
  closeDocument,
  deleteDocument,
  detachDocument,
  readUploads,
  removeUpload,
  type Titled,
  type Upload,
  uploadFiles,
  type Visibility,
} from "./api";
import { useNav } from "./nav";
import { Confirm, matches, Problem, useAction } from "./parts";
import { t, fromServer } from "./texts";

const POLL_MS = 2000;
// Bu kadar belge bir bakışta görülür; daha uzun listede arama kutusu çıkar.
const SEARCH_FROM = 8;

type Props = { bot: Bot; documents: BotDocument[]; addable: Titled[]; reload: () => Promise<void> };

export function Documents({ bot, documents, addable, reload }: Props) {
  const { user, refresh } = useNav();
  const { busy, error, run } = useAction();
  const { uploads, follow } = useUploads(user.id, bot.id, () => Promise.all([reload(), refresh()]));
  const act = (change: () => Promise<unknown>) =>
    run(async () => {
      await change();
      await Promise.all([reload(), refresh()]);
    });

  return (
    <section>
      <h2>{t.documents}</h2>
      <Problem text={error} />
      {documents.length + uploads.length > 0 ? (
        <ul className="documents">
          {documents.map((document) => (
            <li key={document.id}>
              <div>
                <p>{document.title}</p>
                <p className="note">
                  {document.readable && `${t.ready} · `}
                  {t.seenBy(document)}
                </p>
                {!document.readable && <p className="unread">{t.nothingRead}</p>}
                {document.unread.map((place) => (
                  <p className="unread" key={place}>
                    {fromServer(place)}
                  </p>
                ))}
              </div>
              <div className="actions">
                {document.owned && (document.shared_with > 0 || document.visibility !== "private") && (
                  <Confirm
                    opener={t.closeToAll}
                    title={t.closeToAllTitle(document.title)}
                    yes={t.closeToAll}
                    onYes={() => act(() => closeDocument(user.id, document.id))}
                  >
                    {t.closeToAllText}
                  </Confirm>
                )}
                {document.managed && (
                  <Confirm
                    opener={t.delete}
                    title={t.deleteTitle(document.title)}
                    yes={t.deleteDocument}
                    onYes={() => act(() => deleteDocument(user.id, document.id))}
                  >
                    {t.deleteDocumentText(document.bots)}
                  </Confirm>
                )}
                <button
                  className="quiet"
                  aria-label={t.detachDocument(document.title)}
                  disabled={busy}
                  onClick={() => act(() => detachDocument(user.id, bot.id, document.id))}
                >
                  {t.detach}
                </button>
              </div>
            </li>
          ))}
          {uploads.map((upload) => (
            <li key={`upload-${upload.id}`}>
              <div role="status">
                <p>{upload.name}</p>
                {upload.state === "failed" ? (
                  <p className="unread">{t.notRead(fromServer(upload.message))}</p>
                ) : (
                  <p className="note">{upload.state === "reading" ? t.reading : t.inQueue}</p>
                )}
              </div>
              {upload.state !== "reading" && (
                <div className="actions">
                  <button
                    className="quiet"
                    aria-label={t.removeUpload(upload.name)}
                    onClick={() =>
                      run(async () => {
                        await removeUpload(user.id, upload.id);
                        follow(uploads.filter((other) => other !== upload));
                      })
                    }
                  >
                    {t.remove}
                  </button>
                </div>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p className="note">{bot.uses_documents ? t.noneYouCanSee : t.answersGenerally}</p>
      )}
      {uploads.some(isMoving) && <p className="note">{t.youCanLeave}</p>}
      <UploadForm bot={bot} onUploaded={follow} />
      {/* Eklenen belge listeden düşünce seçim ve arama baştan başlar. */}
      {addable.length > 0 && (
        <Library
          key={addable.map(([id]) => id).join()}
          addable={addable}
          busy={busy}
          onAdd={(ids) => act(() => attachDocuments(user.id, bot.id, ids))}
        />
      )}
    </section>
  );
}

const isMoving = (upload: Upload) => upload.state !== "failed";

// Okunan dosya listeden düşer ve belge olur; liste kısalınca onRead çağrılır.
function useUploads(user: number, bot: number, onRead: () => Promise<unknown>) {
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [round, setRound] = useState(0);
  const shown = useRef(0);
  const read = useRef(onRead);
  read.current = onRead;

  function take(next: Upload[]) {
    shown.current = next.length;
    setUploads(next);
  }
  useEffect(() => {
    let over = false;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      let moving = true; // Sunucuya bir an ulaşılamazsa sormaya devam edilir.
      try {
        const next = await readUploads(user, bot);
        if (over) return;
        // Önce belge listesi tazelenir; biten dosya iki listede de yokken görünmez olmasın.
        if (next.length < shown.current) await read.current();
        if (over) return;
        take(next);
        moving = next.some(isMoving);
      } catch {}
      if (moving && !over) timer = setTimeout(poll, POLL_MS);
    }
    void poll();
    return () => {
      over = true;
      clearTimeout(timer);
    };
  }, [user, bot, round]);

  function follow(next: Upload[]) {
    take(next);
    setRound((count) => count + 1);
  }
  return { uploads, follow };
}

function UploadForm({ bot, onUploaded }: { bot: Bot; onUploaded: (uploads: Upload[]) => void }) {
  const { home, user } = useNav();
  const kinds = home.options.upload_kinds;
  const [visibility, setVisibility] = useState<Visibility>("private");
  const { busy, error, run } = useAction();
  const choices: [Visibility, string][] = [["private", t.onlyMe]];
  if (user.department) choices.push(["department", t.departmentOf(user.department)]);
  choices.push(["company", t.everyone]);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const input = form.elements.namedItem("files") as HTMLInputElement;
    void run(async () => {
      onUploaded(await uploadFiles(user.id, bot.id, [...input.files!], visibility));
      input.value = "";
    });
  }

  return (
    <form className="fields" onSubmit={submit}>
      <h3>{t.uploadFile}</h3>
      <Problem text={error} />
      <input type="file" name="files" multiple required accept={kinds.join(",")} aria-label={t.files} />
      <p className="note">{t.uploadHint(kinds.includes(".pptx"))}</p>
      {bot.company ? (
        <p className="note">{t.companyViewers(bot.department)}</p>
      ) : (
        <fieldset>
          <legend>{t.whoSeesFiles}</legend>
          {choices.map(([value, label]) => (
            <label key={value}>
              <input
                type="radio"
                name="visibility"
                checked={value === visibility}
                onChange={() => setVisibility(value)}
              />{" "}
              {label}
            </label>
          ))}
        </fieldset>
      )}
      <div>
        <button className="main" disabled={busy}>
          {busy ? t.sending : t.upload}
        </button>
      </div>
    </form>
  );
}

function Library({ addable, busy, onAdd }: { addable: Titled[]; busy: boolean; onAdd: (ids: number[]) => void }) {
  const [search, setSearch] = useState("");
  const [picked, setPicked] = useState<ReadonlySet<number>>(new Set());
  const shown = addable.filter(([, title]) => matches(search, title));
  const all = shown.length > 0 && shown.every(([id]) => picked.has(id));

  function mark(ids: number[], on: boolean) {
    const next = new Set(picked);
    for (const id of ids) {
      if (on) next.add(id);
      else next.delete(id);
    }
    setPicked(next);
  }

  return (
    <div className="fields">
      <h3>{t.fromLibrary}</h3>
      {addable.length > SEARCH_FROM && (
        <input
          type="search"
          placeholder={t.findDocument}
          aria-label={t.findDocument}
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
      )}
      {shown.length > 0 && (
        <label className="check">
          <input
            type="checkbox"
            checked={all}
            onChange={() =>
              mark(
                shown.map(([id]) => id),
                !all,
              )
            }
          />
          {t.selectAll}
        </label>
      )}
      <ul className="checks" aria-label={t.fromLibrary}>
        {shown.map(([id, title]) => (
          <li key={id}>
            <label className="check">
              <input type="checkbox" checked={picked.has(id)} onChange={() => mark([id], !picked.has(id))} />
              {title}
            </label>
          </li>
        ))}
      </ul>
      <p className="note" role="status">
        {shown.length === 0 && t.noDocumentFound}
      </p>
      <div>
        <button disabled={busy || picked.size === 0} onClick={() => onAdd([...picked])}>
          {t.addDocuments(picked.size)}
        </button>
      </div>
    </div>
  );
}
