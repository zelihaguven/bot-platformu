import { type ReactNode, useState } from "react";
import type { Place } from "./address";
import { type Bot, copyBot, type Listing, readListing, readMarket, removeListing, takeListing } from "./api";
import { Line, Shape } from "./icons";
import { Link, useNav } from "./nav";
import { Confirm, Notice, Problem, useAction, useLoaded } from "./parts";
import { t, fromServer } from "./texts";

// Kopyası alınabilen bot: şirket botu ya da yayındaki ilan.
type Offer = { to: Place; name: string; icon: string; description: string; source: string };

const ofCompany = (bot: Bot): Offer => ({
  ...bot,
  to: { at: "company", bot: bot.id },
  source: fromServer(bot.audience),
});
const ofListing = (listing: Listing): Offer => ({
  ...listing,
  to: { at: "listing", listing: listing.id },
  source: listing.submitter,
});

const lower = (text: string) => text.toLocaleLowerCase(t.language);

export function MarketScreen() {
  const { home, user } = useNav();
  const { waiting, bots } = home.side;
  const { value: listings, refusal } = useLoaded(() => readMarket(user.id));
  const [search, setSearch] = useState("");
  if (refusal) return <Notice>{refusal}</Notice>;

  const words = lower(search).split(/\s+/);
  const offers = [...bots.filter((bot) => bot.company).map(ofCompany), ...(listings ?? []).map(ofListing)]
    .sort((one, other) => one.name.localeCompare(other.name, t.language))
    .filter((offer) => {
      const text = lower([offer.name, offer.description, offer.source].join(" "));
      return words.every((word) => text.includes(word));
    });

  return (
    <main className="panel">
      <div className="home market">
        <h1>
          {t.marketplace}
          {waiting > 0 && <Link to={{ at: "waiting" }}>{t.waiting(waiting)}</Link>}
        </h1>
        <label className="search">
          <Line name="search" />
          <input
            type="search"
            placeholder={t.findBot}
            aria-label={t.findBot}
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
        </label>
        {listings && (
          <>
            <ul className="bots">
              {offers.map((offer) => (
                <li key={JSON.stringify(offer.to)}>
                  <Link to={offer.to}>
                    <Shape name={offer.icon} />
                    <b>{offer.name}</b>
                    <span>{offer.description}</span>
                    <span>{offer.source}</span>
                  </Link>
                </li>
              ))}
            </ul>
            <p className="note" id="none" role="status">
              {offers.length === 0 && t.noBotFound}
            </p>
          </>
        )}
      </div>
    </main>
  );
}

export function CompanyOffer({ bot }: { bot: Bot }) {
  const { user } = useNav();
  if (!bot.company) return <Notice>{t.botClosed}</Notice>;
  return (
    <OfferPage
      offer={ofCompany(bot)}
      from={fromServer(bot.audience)}
      documents={bot.documents}
      noDocuments={bot.uses_documents ? t.addYourOwn : t.answersWithoutDocuments}
      onTake={() => copyBot(user.id, bot.id)}
    />
  );
}

export function ListingOffer({ id }: { id: number }) {
  const { user, go } = useNav();
  const { value: listing, refusal } = useLoaded(() => readListing(user.id, id));
  const removing = useAction();
  if (refusal) return <Notice>{refusal}</Notice>;
  if (!listing) return <main className="panel" />;
  const { documents, documents_withheld: withheld } = listing;
  return (
    <OfferPage
      offer={ofListing(listing)}
      from={t.listedBy(listing.submitter, listing.state)}
      documents={documents}
      noDocuments={withheld ? undefined : t.addYourOwn}
      withheld={withheld ? t.documentsWithheld(documents.length > 0) : undefined}
      onTake={listing.state === "listed" ? () => takeListing(user.id, id) : undefined}
    >
      {(listing.mine || user.is_admin) && (
        <div className="end-of-bot">
          <Problem text={removing.error} />
          <Confirm
            opener={t.remove}
            title={t.removeTitle(listing.name)}
            yes={t.remove}
            onYes={() =>
              removing.run(async () => {
                await removeListing(user.id, id);
                go({ at: "market" });
              })
            }
          >
            {t.removeText}
          </Confirm>
        </div>
      )}
    </OfferPage>
  );
}

type OfferProps = {
  offer: Offer;
  from: string;
  documents: string[];
  noDocuments?: string;
  withheld?: string;
  onTake?: () => Promise<number>;
  children?: ReactNode;
};

function OfferPage({ offer, from, documents, noDocuments, withheld, onTake, children }: OfferProps) {
  const { go } = useNav();
  const { busy, error, run } = useAction();
  return (
    <main className="panel">
      <BackToMarket title={t.marketplace} />
      <div className="page offer">
        <Shape name={offer.icon} />
        <h2>{offer.name}</h2>
        <p className="note">{from}</p>
        {offer.description && <p className="lead">{offer.description}</p>}
        <Problem text={error} />
        {onTake && (
          <button
            className="main"
            disabled={busy}
            onClick={() => run(async () => go({ at: "edit", bot: await onTake(), copied: true }))}
          >
            {t.copyBot}
          </button>
        )}
        <h3>{t.documents}</h3>
        {documents.length > 0 ? (
          <ul className="plain">
            {documents.map((title) => (
              <li key={title}>{title}</li>
            ))}
          </ul>
        ) : (
          noDocuments && <p className="note">{noDocuments}</p>
        )}
        {withheld && <p className="note">{withheld}</p>}
        {children}
      </div>
    </main>
  );
}

export function BackToMarket({ title }: { title: string }) {
  return (
    <header className="bar">
      <Link className="icon" to={{ at: "market" }} title={t.back} aria-label={t.backToMarket}>
        <Line name="left" />
      </Link>
      <h1>{title}</h1>
    </header>
  );
}
