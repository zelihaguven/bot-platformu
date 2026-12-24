import { type FormEvent, useRef, useState } from "react";
import { approveListing, readWaiting, rejectListing, type Waiting } from "./api";
import { Shape } from "./icons";
import { BackToMarket } from "./MarketScreen";
import { useNav } from "./nav";
import { Notice, Problem, useAction, useLoaded } from "./parts";
import { t } from "./texts";

export function WaitingScreen() {
  const { user, refresh } = useNav();
  const { value: waiting, refusal, reload } = useLoaded(() => readWaiting(user.id));
  const [chosen, setChosen] = useState<number>();
  const { busy, error, run } = useAction();
  if (!user.is_admin) return <Notice>{t.onlyAdminApproves}</Notice>;
  if (refusal) return <Notice>{refusal}</Notice>;

  // Seçilmemişse en çok bekleyen açık gelir.
  const open = waiting?.find((item) => item.listing.id === chosen) ?? waiting?.[0];
  // İlan bu arada geri çekilmiş olabilir; olmasa da liste tazelenir.
  const decide = (decision: () => Promise<void>) =>
    run(() => decision().finally(() => Promise.all([reload(), refresh()])));

  return (
    <main className="panel">
      <BackToMarket title={t.waitingTitle} />
      {waiting && (
        <div className="page">
          <Problem text={error} />
          {waiting.length === 0 && <p>{t.nothingWaits}</p>}
          <ul className="queue">
            {waiting.map((item) => (
              <li key={item.listing.id}>
                <div className="head">
                  <Shape name={item.listing.icon} />
                  <p>
                    <b>{item.listing.name}</b>
                    <span className="note">
                      {item.listing.submitter}, {t.daysAgo(item.listing.submitted_at)}
                    </span>
                  </p>
                  {item !== open && (
                    <button aria-label={t.examineBot(item.listing.name)} onClick={() => setChosen(item.listing.id)}>
                      {t.examine}
                    </button>
                  )}
                </div>
                {item === open && (
                  <Proposal
                    item={item}
                    busy={busy}
                    onApprove={() => decide(() => approveListing(user.id, item.listing.id))}
                    onReject={(reason) => decide(() => rejectListing(user.id, item.listing.id, reason))}
                  />
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </main>
  );
}

type ProposalProps = { item: Waiting; busy: boolean; onApprove: () => void; onReject: (reason: string) => void };

function Proposal({ item: { listing, text, documents }, busy, onApprove, onReject }: ProposalProps) {
  const { home, user } = useNav();
  const dialog = useRef<HTMLDialogElement>(null);
  const [reason, setReason] = useState("");

  function reject(event: FormEvent) {
    event.preventDefault();
    dialog.current?.close();
    onReject(reason);
  }

  return (
    <div className="open">
      <p>{text.description}</p>
      <h3>{t.instructions}</h3>
      <p className="text">{text.instructions}</p>
      {text.glossary.length > 0 && (
        <>
          <h3>{t.glossary}</h3>
          <p className="text">{text.glossary.map((term) => term.join(" = ")).join("\n")}</p>
        </>
      )}
      {documents.length > 0 && (
        <>
          <h3>{t.documents}</h3>
          <ul className="plain">
            {documents.map((document) => (
              <li key={document.id}>
                <a href={`/listing-file?user=${user.id}&listing=${listing.id}&document=${document.id}`} target="_blank">
                  {document.title}
                </a>{" "}
                <span>{t.allowed(document)}</span>
              </li>
            ))}
          </ul>
        </>
      )}
      <div className="row">
        <button className="main" disabled={busy} onClick={onApprove}>
          {t.approve}
        </button>
        <button disabled={busy} onClick={() => dialog.current?.showModal()}>
          {t.reject}
        </button>
      </div>
      <dialog ref={dialog} aria-labelledby="reject-title">
        <form onSubmit={reject}>
          <h2 id="reject-title">{t.whyReject(listing.name)}</h2>
          <input
            aria-label={t.reason}
            maxLength={home.options.reason_limit}
            required
            autoFocus
            value={reason}
            onChange={(event) => setReason(event.target.value)}
          />
          <button type="button" onClick={() => dialog.current?.close()}>
            {t.cancel}
          </button>
          <button className="danger">{t.reject}</button>
        </form>
      </dialog>
    </div>
  );
}
