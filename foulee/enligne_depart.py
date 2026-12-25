"""« Supprimer mon compte » (Foulée en ligne) : la question posée dans Réglages → Connexions, et la page « Le garder » qu'on voit en
se reconnectant dans les sept jours. Ce qui se passe dans la base est dans relais/departs.py."""

from __future__ import annotations

import logging
from datetime import timedelta

from fastapi import Body, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from .enligne_compte import _need, open_in_browser, space_session
from .enligne_pages import esc, login_page, page
from .francais import day_text
from .relais import courriel, departs, store

log = logging.getLogger("foulee.enligne")


def closing_page(row: dict, token: str) -> HTMLResponse:
    """Le bon mot de passe, sur un compte qui s'efface : à lui de dire s'il le garde."""
    return page("Ton compte est fermé", f"""<div class="card"><h1>Ton compte est fermé</h1>
<p>Tu as supprimé le compte « {esc(row['identifiant'])} ». Tout s'efface le <b>{day_text(row['efface_le'])}</b>.</p>
<p>Tu changes d'avis ? Garde-le : tu retrouves tout comme avant.</p>
<form method="post" action="/compte/garder"><input type="hidden" name="jeton" value="{esc(token)}">
<button class="primary" type="submit">Le garder</button></form></div>
<p class="hint">Sinon, il n'y a rien à faire : ferme cette page. <a href="/connexion">Retour à la connexion</a></p>""")


def shut_page(row) -> HTMLResponse | None:
    """Après le bon mot de passe d'un compte fermé (``row`` : le compte) : sa page « Le garder », s'il est encore temps."""
    with store.session() as conn:
        leaving = departs.pending(conn, row["id"])
        if leaving is None or leaving["efface_le"] <= store.now():
            return None
        return closing_page({**dict(row), "efface_le": leaving["efface_le"]}, departs.ticket(conn, row["id"]))


def install(app: FastAPI, throttle) -> None:
    @app.get("/api/en-ligne/compte/depart")
    def before_leaving(request: Request) -> dict:
        """Ce qui va se passer, dit avant de demander le mot de passe."""
        me = _need(request)["id"]
        with store.session() as conn:
            row = conn.execute("SELECT c.*, k.nom AS coach FROM comptes c LEFT JOIN comptes k ON k.id = c.coach_id WHERE c.id = ?", (me,)).fetchone()
            why_not = departs.refusal(conn, row)
            to = departs.address(conn, me)
            return {"possible": why_not is None, **({"raison": why_not} if why_not else {}),
                    "efface_le": (store.local_now() + timedelta(days=departs.DAYS)).date().isoformat(),
                    "coach": row["coach"], "eleves": len(departs._group(conn, me)) if row["role"] == "coach" else 0,
                    "claude": conn.execute("SELECT 1 FROM claude_jetons WHERE compte_id = ?", (me,)).fetchone() is not None,
                    "courriel": courriel.masked(to) if to else None}

    @app.post("/api/en-ligne/compte/supprimer")
    def leave(request: Request, payload: dict = Body(...)) -> dict:  # noqa: B008
        me = _need(request)["id"]
        keys = (f"depart:{me}",)
        if throttle.blocked(*keys):
            raise HTTPException(429, "Trop d'essais : réessaie dans 15 minutes.")
        kept = space_session(me)
        with store.session() as conn:
            row = conn.execute("SELECT * FROM comptes WHERE id = ?", (me,)).fetchone()
            if not store.check_password(str(payload.get("mot_de_passe") or ""), row["mot_de_passe"]):
                throttle.failure(*keys)
                raise HTTPException(400, "Mot de passe incorrect.")
            to = departs.address(conn, me)
            try:
                until = departs.close(conn, row, keep_session=kept)
            except store.RelayError as exc:
                raise HTTPException(400, str(exc)) from None
        throttle.success(*keys)
        return {"efface_le": until[:10], "courriel": courriel.masked(to) if to else None}

    @app.post("/compte/garder", response_class=HTMLResponse)
    def keep(request: Request, jeton: str = Form("")):
        with store.session() as conn:
            me = departs.holder(conn, jeton)
            if me is None:
                return login_page("Cette page a expiré : reconnecte-toi pour garder ton compte.", status=400)
            departs.keep(conn, me)
            token = store.open_session(conn, me, "navigateur (en ligne)")
        response = RedirectResponse("/", status_code=303)
        open_in_browser(request, response, me, token)
        return response
