import { useState } from "react";
import { type Bot, type BotText, createBot, deleteBot, type Listing, readBot, saveBot } from "./api";
import { BotFields } from "./BotFields";
import { Documents } from "./Documents";
import { Shape } from "./icons";
import { Link, useNav } from "./nav";
import { Confirm, Notice, Problem, useAction, useLoaded } from "./parts";
import { t } from "./texts";

export function NewBotScreen() {
  const { home, user, go } = useNav();
  const { bots } = home.side;
  // Seçmeden kurulan botlar da birbirinden ayrılsın diye sıradaki şekil önerilir.
  const icons = Object.keys(home.options.icons);
  const [empty] = useState<BotText>({
    name: "",
    instructions: "",
    glossary: [],
    icon: icons[bots.length % icons.length]!,
    description: "",
  });
  return (
    <main className="panel">
      <header className="bar">
        <h1>{t.newBot}</h1>
      </header>
      <div className="page">
        <BotFields
          text={empty}
          isNew
          onSave={async (text, audience) => go({ at: "edit", bot: await createBot(user.id, { ...text, ...audience }) })}
        />
      </div>
    </main>
  );
}

export function BotScreen({ bot, copied }: { bot: Bot; copied?: boolean }) {
  const { user, go, refresh } = useNav();
  const { value: form, refusal, reload } = useLoaded(() => readBot(user.id, bot.id));
  const deleting = useAction();
  if (refusal) return <Notice>{refusal}</Notice>;

  const listings = form?.listings ?? [];
  return (
    <main className="panel">
      <header className="bar">
        <Shape name={bot.icon} />
        <h1>{bot.name}</h1>
        <div className="tools">
          {form && !bot.company && (
            <>
              {listings.at(-1)?.state !== "rejected" && (
                <Link className="button" to={{ at: "submit", bot: bot.id }}>
                  {listings.length ? t.submitAgain : t.submit}
                </Link>
              )}
              <Link className="button" to={{ at: "share", bot: bot.id }}>
                {t.share}
              </Link>
            </>
          )}
          <Link className="button" to={{ at: "talk", bot: bot.id }}>
            {t.askBot}
          </Link>
        </div>
      </header>
      {form && (
        <div className="page">
          {copied && (
            <p className="done" role="status">
              {t.copyIsYours}
            </p>
          )}
          {listings.map((listing) => (
            <ListingState key={listing.id} listing={listing} bot={bot.id} />
          ))}
          <BotFields
            text={form.text}
            old={form.old_instructions}
            onSave={async (text) => {
              await saveBot(user.id, bot.id, text);
              await Promise.all([reload(), refresh()]);
            }}
          />
          <Documents bot={bot} documents={form.documents} addable={form.addable} reload={reload} />
          <div className="end-of-bot">
            <Problem text={deleting.error} />
            <Confirm
              opener={t.deleteBot}
              title={t.deleteTitle(bot.name)}
              yes={t.deleteBot}
              onYes={() =>
                deleting.run(async () => {
                  await deleteBot(user.id, bot.id);
                  go({ at: "home" });
                })
              }
            >
              {bot.company && t.deleteCompanyBot} {t.deleteBotText}
            </Confirm>
          </div>
        </div>
      )}
    </main>
  );
}

function ListingState({ listing, bot }: { listing: Listing; bot: number }) {
  if (listing.state === "rejected") {
    return (
      <p className="errors">
        {t.rejected(listing.rejection ?? "")} <Link to={{ at: "submit", bot }}>{t.submitAgain}</Link>
      </p>
    );
  }
  return (
    <p className="done">
      <Link to={{ at: "listing", listing: listing.id }}>{t.marketplace}</Link>
      {": "}
      {listing.state === "listed" ? t.isListed : t.isWaiting}
    </p>
  );
}
