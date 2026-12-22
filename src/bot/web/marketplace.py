"""Marketplace sayfaları: gezme, tek bot, kendi botunu önerme ve yöneticinin onayı."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import date, datetime
from typing import Annotated, Any

import psycopg
from fastapi import APIRouter, Form, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from bot.building import bot_documents, read_bot
from bot.marketplace import (
    DESCRIPTION_LIMIT,
    Listing,
    State,
    approve_listing,
    bot_listings,
    listing_documents,
    listing_text,
    listings,
    read_listing,
    reject_listing,
    remove_listing,
    submit_listing,
    take_listing,
    waiting_listings,
)
from bot.web.sidebar import Bot, read_sidebar

_REASON_LIMIT = 300

Person = Annotated[int, Form()]


@dataclass(frozen=True)
class Offer:
    """Kopyası alınabilen bot: şirket botu ya da yayındaki ilan."""

    page: str
    copy_action: str
    name: str
    icon: str
    description: str
    source: str
    documents: list[str]
    """Yalnız bakan kişinin görebildikleri."""
    documents_withheld: bool = False
    """İlanda bakan kişinin göremediği belge de var."""
    general: bool = False
    """Belge kullanmayan şirket botu; ilanda bilinmez."""


@dataclass(frozen=True)
class MarketplacePages:
    connect: Callable[[], AbstractContextManager[psycopg.Connection]]
    templates: Jinja2Templates

    def routes(self) -> APIRouter:
        routes = APIRouter(prefix="/marketplace")
        routes.get("")(self.browse)
        routes.get("/waiting")(self.waiting)
        routes.get("/company/{bot_id}")(self.company_bot)
        routes.get("/submit/{bot_id}")(self.offer_bot)
        routes.post("/submit/{bot_id}")(self.submit)
        routes.get("/{listing_id}")(self.listing)
        routes.post("/{listing_id}/take")(self.take)
        routes.post("/{listing_id}/remove")(self.remove)
        routes.post("/{listing_id}/approve")(self.approve)
        routes.post("/{listing_id}/reject")(self.reject)
        return routes

    def show(
        self, request: Request, db: psycopg.Connection, template: str, user: int, **context: Any
    ) -> HTMLResponse:
        context = {"side": read_sidebar(db, user), "bot": None, "in_market": True} | context
        status = 422 if context.get("error") else 200
        return self.templates.TemplateResponse(request, template, context, status_code=status)

    def browse(self, request: Request, user: int) -> HTMLResponse:
        with self.connect() as db:
            company = [_of_company(bot) for bot in read_sidebar(db, user).bots if bot.company]
            offers = company + [_of_listing(item) for item in listings(db, user)]
            offers.sort(key=lambda offer: offer.name.casefold())
            return self.show(request, db, "market.html", user, offers=offers)

    def company_bot(self, request: Request, bot_id: int, user: int) -> HTMLResponse:
        with self.connect() as db:
            bots = read_sidebar(db, user).bots
            bot = next((bot for bot in bots if bot.id == bot_id and bot.company), None)
            if bot is None:
                raise PermissionError("Bu bot yok ya da sana açık değil")
            return self.show(request, db, "offer.html", user, offer=_of_company(bot))

    def listing(self, request: Request, listing_id: int, user: int) -> HTMLResponse:
        with self.connect() as db:
            listing = read_listing(db, user, listing_id)
            return self.show(
                request, db, "offer.html", user, offer=_of_listing(listing), listing=listing
            )

    def take(self, listing_id: int, user: Person) -> Response:
        with self.connect() as db:
            copy = take_listing(db, user, listing_id)
        return _to(f"/bots/{copy}?user={user}&copied=1")

    def remove(self, listing_id: int, user: Person) -> Response:
        with self.connect() as db:
            remove_listing(db, user, listing_id)
        return _to(f"/marketplace?user={user}")

    def offer_bot(
        self,
        request: Request,
        bot_id: int,
        user: int,
    ) -> HTMLResponse:
        with self.connect() as db:
            earlier = [listing.description for listing in bot_listings(db, user, bot_id)]
            description = read_bot(db, user, bot_id).description
            return self.submission(request, db, user, bot_id, (earlier or [description])[-1])

    def submission(
        self,
        request: Request,
        db: psycopg.Connection,
        user: int,
        bot_id: int,
        description: str,
        error: str = "",
    ) -> HTMLResponse:
        bot = next((bot for bot in read_sidebar(db, user).bots if bot.id == bot_id), None)
        if bot is None or bot.company:
            raise PermissionError("Bir botu yalnız sahibi önerebilir")
        return self.show(
            request,
            db,
            "submit.html",
            user,
            in_market=False,
            bot=bot,
            documents=bot_documents(db, user, bot_id),
            description=description,
            description_limit=DESCRIPTION_LIMIT,
            error=error,
        )

    def submit(
        self,
        request: Request,
        bot_id: int,
        user: Person,
        description: Annotated[str, Form()] = "",
        with_documents: Annotated[bool, Form()] = False,
        document: Annotated[list[int], Form()] = [],  # noqa: B006
    ) -> Response:
        with self.connect() as db:
            try:
                submit_listing(db, user, bot_id, description, document if with_documents else ())
            except ValueError as error:
                return self.submission(request, db, user, bot_id, description, str(error))
        return _to(f"/bots/{bot_id}?user={user}")

    def waiting(self, request: Request, user: int, open: int | None = None) -> HTMLResponse:
        """`open` seçilmemişse en çok bekleyen açık gelir."""
        with self.connect() as db:
            return self.queue(request, db, user, open)

    def queue(
        self,
        request: Request,
        db: psycopg.Connection,
        user: int,
        opened: int | None = None,
        error: str = "",
    ) -> HTMLResponse:
        side = read_sidebar(db, user)
        if side.user is None or not side.user.is_admin:
            raise PermissionError("Onay bekleyenleri yalnız yönetici görebilir")
        waiting = waiting_listings(db, user)
        chosen = next(
            (item for item in waiting if item.id == opened), waiting[0] if waiting else None
        )
        return self.show(
            request,
            db,
            "waiting.html",
            user,
            waiting=[(item, days_ago(item.submitted_at)) for item in waiting],
            chosen=chosen,
            text=listing_text(db, user, chosen.id) if chosen else None,
            documents=listing_documents(db, user, chosen.id) if chosen else [],
            reason_limit=_REASON_LIMIT,
            error=error,
        )

    def approve(self, request: Request, listing_id: int, user: Person) -> Response:
        return self.decide(request, user, lambda db: approve_listing(db, user, listing_id))

    def reject(
        self,
        request: Request,
        listing_id: int,
        user: Person,
        reason: Annotated[str, Form(max_length=_REASON_LIMIT)] = "",
    ) -> Response:
        return self.decide(request, user, lambda db: reject_listing(db, user, listing_id, reason))

    def decide(
        self, request: Request, user: int, decision: Callable[[psycopg.Connection], None]
    ) -> Response:
        with self.connect() as db:
            try:
                decision(db)
            except ValueError as error:
                return self.queue(request, db, user, error=str(error))
        return _to(f"/marketplace/waiting?user={user}")


def days_ago(moment: datetime, today: date | None = None) -> str:
    days = ((today or date.today()) - moment.astimezone().date()).days
    return {0: "bugün", 1: "dün"}.get(max(days, 0), f"{days} gün önce")


def _of_company(bot: Bot) -> Offer:
    return Offer(
        f"/marketplace/company/{bot.id}",
        f"/bots/{bot.id}/copy",
        bot.name,
        bot.icon,
        bot.description,
        bot.audience,
        bot.documents,
        general=not bot.uses_documents,
    )


def _of_listing(listing: Listing) -> Offer:
    return Offer(
        f"/marketplace/{listing.id}",
        f"/marketplace/{listing.id}/take" if listing.state is State.LISTED else "",
        listing.name,
        listing.icon,
        listing.description,
        listing.submitter,
        listing.documents,
        documents_withheld=listing.documents_withheld,
    )


def _to(address: str) -> RedirectResponse:
    return RedirectResponse(address, status_code=303)
