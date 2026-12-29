"""Les pages de Foulée en ligne vues sans être connecté (connexion, inscription, mot de passe oublié, accord d'un
parent, maintenance), et l'habillage commun à toutes."""

from __future__ import annotations

import html
import re
from typing import Any
from urllib.parse import quote

from fastapi import Request
from fastapi.responses import HTMLResponse

from . import __version__
from .francais import spaces
from .relais import service, store

MINOR_AGE = 15

LOGO = ('<svg viewBox="0 0 32 32" width="{s}" height="{s}" aria-hidden="true"><rect width="32" height="32" rx="7" '
        'fill="#182020"/><rect x="8" y="6" width="5.5" height="20" rx="1.2" fill="#fff"/><rect x="8" y="6" '
        'width="16.5" height="5.5" rx="1.2" fill="#fff"/><rect x="8" y="14.5" width="12.5" height="5.5" rx="1.2" '
        'fill="#d3263a"/></svg>')

STYLE = """
@font-face { font-family: Barlow; font-weight: 400; src: url(/static/fonts/barlow-latin-400-normal.woff2) format("woff2"); }
@font-face { font-family: Barlow; font-weight: 600; src: url(/static/fonts/barlow-latin-600-normal.woff2) format("woff2"); }
@font-face { font-family: Barlow; font-weight: 700; src: url(/static/fonts/barlow-latin-700-normal.woff2) format("woff2"); }
:root { color-scheme: dark; --page: #101614; --surface: #182020; --surface-2: #1e2827; --ink: #e8eeeb;
  --ink-2: #aeb9b4; --muted: #84908a; --hair: #29332f; --red: #d3263a; --focus: #3987e5; --good: #1fae7b;
  --bad: #e66767; --warn: #e0a72e; }
* { box-sizing: border-box; }
body { margin: 0; background: var(--page); color: var(--ink); font: 16px/1.5 Barlow, system-ui, sans-serif; }
a { color: var(--ink); text-decoration-color: var(--red); text-underline-offset: 3px; }
main { max-width: 440px; margin: 0 auto; padding: 48px 16px 64px; }
main.wide { max-width: 1100px; }
.brand { display: flex; align-items: center; gap: 12px; font-weight: 700; font-size: 26px; margin-bottom: 28px; }
.brand small { font-weight: 400; color: var(--muted); font-size: 15px; margin-left: auto; }
.card { background: var(--surface); border: 1px solid var(--hair); border-radius: 14px; padding: 22px; margin-bottom: 18px; }
h1 { font-size: 22px; margin: 0 0 6px; } h2 { font-size: 18px; margin: 0 0 12px; }
p.hint, .hint { color: var(--muted); font-size: 14px; }
p.field-hint { margin: 6px 0 0; font-size: 13px; }
label { display: block; margin: 14px 0 0; font-size: 14px; color: var(--ink-2); }
input[type=text], input[type=password], input[type=email], select { width: 100%; margin-top: 6px; padding: 11px 12px;
  border-radius: 10px; border: 1px solid var(--hair); background: var(--surface-2); color: var(--ink); font: inherit; }
input:focus, select:focus, button:focus-visible { outline: 2px solid var(--focus); outline-offset: 1px; }
label.check { display: flex; gap: 10px; align-items: flex-start; color: var(--ink); }
label.check input { margin-top: 4px; }
button, .btn { display: inline-flex; align-items: center; justify-content: center; gap: 8px; margin-top: 18px;
  padding: 11px 16px; border-radius: 10px; border: 1px solid var(--hair); background: var(--surface-2); color: var(--ink);
  font: 600 15px Barlow, system-ui, sans-serif; cursor: pointer; text-decoration: none; }
button.primary, .btn.primary { background: var(--ink); color: var(--page); border-color: var(--ink); width: 100%; }
button.small { margin: 0; padding: 6px 10px; font-size: 13px; }
button.danger { color: var(--bad); }
.msg { padding: 10px 12px; border-radius: 10px; background: rgba(230, 103, 103, .12); color: var(--bad); margin: 0 0 12px; }
.msg.ok { background: rgba(31, 174, 123, .12); color: var(--good); }
.msg.toast { position: fixed; left: 50%; bottom: 20px; transform: translateX(-50%); z-index: 60; margin: 0;
  width: max-content; max-width: min(92vw, 640px); padding: 12px 16px; cursor: pointer; background: #2a1a1c;
  border: 1px solid rgba(230, 103, 103, .5); box-shadow: 0 10px 30px rgba(0, 0, 0, .45); animation: toast-in .2s ease-out; }
.msg.toast.ok { background: #13281f; border-color: rgba(31, 174, 123, .5); }
@keyframes toast-in { from { opacity: 0; transform: translate(-50%, 10px); } }
table { width: 100%; border-collapse: collapse; font-size: 14px; }
th, td { text-align: left; padding: 8px 6px; border-bottom: 1px solid var(--hair); vertical-align: top; }
th { color: var(--muted); font-weight: 600; }
.chip { display: inline-block; padding: 1px 8px; border-radius: 99px; font-size: 12px; background: var(--surface-2);
  border: 1px solid var(--hair); color: var(--ink-2); white-space: nowrap; }
.chip.good { color: var(--good); } .chip.warn { color: var(--warn); } .chip.bad { color: var(--bad); }
.row { display: flex; gap: 10px; flex-wrap: wrap; align-items: end; }
.row > * { flex: 1 1 180px; }
code { font: 600 15px ui-monospace, Consolas, monospace; background: var(--surface-2); padding: 2px 6px; border-radius: 6px; }
p.hint > code { white-space: nowrap; font-size: 13px; }   /* une commande ne se coupe pas à son tiret */
.actions { display: flex; gap: 6px; flex-wrap: wrap; }
.scroll { overflow-x: auto; }
footer { color: var(--muted); font-size: 13px; text-align: center; margin-top: 28px; }
"""


# Un double-clic sur « Créer mon compte » l'envoyait deux fois : le premier créait le compte, le second répondait que
# l'inscription n'existait plus. Un formulaire parti ne repart pas (huit secondes, ou en revenant sur la page).
ONCE = """<script>addEventListener("submit", (e) => { const f = e.target;
  if (f.dataset.parti) { e.preventDefault(); return; }
  f.dataset.parti = "1"; setTimeout(() => { delete f.dataset.parti; }, 8000); });
addEventListener("pageshow", () => document.querySelectorAll("form").forEach((f) => { delete f.dataset.parti; }));</script>"""


# L'identifiant se remplit pendant qu'on tape son nom (comme store.ident_from_name), tant qu'on n'y a pas touché
PROPOSE = """<script>{ const nom = document.querySelector("[name=nom]"), box = document.querySelector("[data-propose]");
let mine = box.value !== "";
box.addEventListener("input", () => { mine = box.value !== ""; });
nom.addEventListener("input", () => { if (mine) return;
  const ident = nom.value.toLowerCase().replaceAll("œ", "oe").replaceAll("æ", "ae").normalize("NFD").replace(/[\\u0300-\\u036f'’]/g, "")
    .replace(/[^a-z0-9-]+/g, ".").replace(/^[.-]+|[.-]+$/g, "").slice(0, 28).replace(/[.-]+$/, "");
  box.value = ident.length > 2 ? ident : ""; }); }</script>"""


# « J'ai moins de 15 ans » : le champ du parent n'existe que si la case est cochée. Désactivé, il ne bloque pas l'envoi
# sans rien montrer ; affiché, il est obligatoire, et le navigateur y amène sans vider les mots de passe déjà tapés.
# `pageshow` : en revenant en arrière, le navigateur recoche la case sans prévenir la page.
MINOR = """<script>{ const box = document.querySelector("[name=moins15]"), zone = document.getElementById("parent");
const sync = () => { zone.hidden = !box.checked; zone.querySelector("input").disabled = !box.checked; };
box.addEventListener("change", sync); addEventListener("pageshow", sync); sync();
const wrong = document.getElementById("erreur-age");
if (wrong) { wrong.scrollIntoView({ block: "center" }); zone.querySelector("input").focus({ preventScroll: true }); } }</script>"""


def page(title: str, body: str, *, wide: bool = False, script: str = "", status: int = 200) -> HTMLResponse:
    text = f"""<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{html.escape(title)} · Foulée</title>
<meta name="theme-color" content="#182020"><link rel="icon" href="data:image/svg+xml,{quote(LOGO.format(s=32))}">
<style>{STYLE}</style></head><body><main class="{'wide' if wide else ''}">
<div class="brand">{LOGO.format(s=40)}<span>Foulée</span><small>en ligne</small></div>
{body}
<footer>Foulée {html.escape(__version__)} · <a href="/notice.pdf" target="_blank">La notice (PDF)</a> · <a href="{site_url('/confidentialite')}">Confidentialité</a> ·
<a href="{site_url('/conditions')}">Conditions d'utilisation</a></footer></main>{script or (ONCE if "<form" in body else "")}</body></html>"""
    response = HTMLResponse(spaces(text), status_code=status)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    return response


def site_url(path: str = "/") -> str:
    from .relais import hotes

    domain = hotes.domain()
    return f"https://{domain}{path}" if domain else path


def origin(request: Request) -> str:
    """L'adresse publique de l'appli (https://app.<domaine>), pour les liens envoyés par e-mail ou copiés : derrière
    le tunnel, la requête arrive en http sur la machine."""
    from .relais import hotes

    domain = hotes.domain()
    return f"https://app.{domain}" if domain else str(request.base_url).rstrip("/")


def esc(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def service_settings() -> dict:
    """Les réglages du service, choisis par l'administrateur (relus au plus toutes les 10 secondes)."""
    return service.cached(store.session)


def next_page(value: str | None) -> str:
    """Où aller après la connexion : seulement la page « Autoriser Claude » (claude_en_ligne.py), jamais ailleurs."""
    value = (value or "").strip()
    return value if re.fullmatch(r"/claude/autoriser\?demande=[A-Za-z0-9_-]{16,64}", value) else ""


def login_page(message: str = "", ident: str = "", status: int = 200, *, adding: bool = False,
               suite: str = "") -> HTMLResponse:
    head = ("<h1>Ajouter un compte</h1><p class=\"hint\">Celui d'une autre personne qui utilise ce navigateur (ta famille, "
            "par exemple). Les comptes déjà ouverts restent dans le menu en haut à droite de l'Accueil : tu passes de "
            "l'un à l'autre sans retaper de mot de passe.</p>" if adding
            else "<h1>Connexion</h1><p class=\"hint\">Avec ton e-mail ou ton identifiant, comme tu préfères.</p>")
    back = '<p class="hint"><a href="/#/vue/accueil">Annuler</a></p>' if adding else ""
    return page("Connexion", f"""<div class="card">{head}
{f'<p class="msg">{esc(message)}</p>' if message else ''}
<form method="post" action="/connexion">{'<input type="hidden" name="ajout" value="1">' if adding else ''}{f'<input type="hidden" name="suite" value="{esc(suite)}">' if suite else ''}
<label>E-mail ou identifiant<input type="text" name="identifiant" value="{esc(ident)}" autocomplete="username" autocapitalize="off" spellcheck="false" required></label>
<label>Mot de passe<input type="password" name="mot_de_passe" autocomplete="current-password" required></label>
<button class="primary" type="submit">Se connecter</button></form>
{'' if adding else '<p class="hint"><a href="/mot-de-passe-oublie">Mot de passe oublié ?</a></p>'}</div>{back}
<p class="hint">Pas encore de compte ? Il te faut un code d'inscription, donné par ton coach ou par le club :
<a href="/inscription">je m'inscris</a>.</p>""", status=status)


def forgot_page(message: str = "", ident: str = "", status: int = 200) -> HTMLResponse:
    """« Mot de passe oublié », premier temps : l'adresse ou l'identifiant."""
    return page("Mot de passe oublié", f"""<div class="card"><h1>Mot de passe oublié</h1>
<p class="hint">Un code à six chiffres part à l'adresse e-mail confirmée de ton compte (celle de l'inscription, ou des
réglages de notifications).</p>
{f'<p class="msg">{esc(message)}</p>' if message else ''}
<form method="post" action="/mot-de-passe-oublie">
<label>Ton e-mail ou ton identifiant<input type="text" name="identifiant" value="{esc(ident)}" autocomplete="username" autocapitalize="off" spellcheck="false" required autofocus></label>
<button class="primary" type="submit">Recevoir un code</button></form></div>
<p class="hint"><a href="/connexion">Retour à la connexion</a></p>""", status=status)


def forgot_mail(codes: list) -> tuple[str, str]:
    """L'objet et le texte de l'e-mail « Mot de passe oublié » : (compte, code) pour chaque compte de l'adresse. Il
    rappelle l'identifiant, que beaucoup oublient avec le mot de passe."""
    end = "\n\nTu n'as rien demandé ? Ignore cet e-mail : sans le code, ton mot de passe ne change pas."
    if len(codes) == 1:
        row, pin = codes[0]
        return f"Foulée : ton code {pin}", (
            f"Ton code pour changer ton mot de passe : {pin}\n\nIl vaut {store.RESET_MINUTES} minutes.\n\n"
            f"Pour te connecter ensuite, tape ton e-mail ou ton identifiant : {row['identifiant']}." + end)
    lines = "\n".join(f"« {row['identifiant']} » ({row['nom']}) : {pin}" for row, pin in codes)
    return "Foulée : tes codes", (
        f"Plusieurs comptes ont cette adresse. Prends le code de celui dont tu veux changer le mot de passe :\n\n{lines}"
        f"\n\nIls valent {store.RESET_MINUTES} minutes." + end)


def reset_page(token: str, message: str = "", status: int = 200) -> HTMLResponse:
    """« Mot de passe oublié », deuxième temps : le code reçu et le nouveau mot de passe. Même page que le compte
    existe ou non : elle ne dit pas si un identifiant ou une adresse est connu."""
    return page("Mot de passe oublié", f"""<div class="card"><h1>Nouveau mot de passe</h1>
<p>Si ce compte a une adresse e-mail confirmée, un code à six chiffres vient d'y partir. Il vaut
{store.RESET_MINUTES} minutes ; regarde aussi dans les indésirables.</p>
{f'<p class="msg">{esc(message)}</p>' if message else ''}
<form method="post" action="/mot-de-passe-oublie/changer"><input type="hidden" name="jeton" value="{esc(token)}">
<label>Code reçu par e-mail<input type="text" name="code_email" inputmode="numeric" autocomplete="one-time-code" maxlength="7" pattern="[0-9 ]*" required autofocus></label>
<label>Nouveau mot de passe (10 caractères au moins)<input type="password" name="mot_de_passe" autocomplete="new-password" required></label>
<label>Le même, pour confirmer<input type="password" name="mot_de_passe2" autocomplete="new-password" required></label>
<button class="primary" type="submit">Changer mon mot de passe</button></form></div>
<p class="hint">Rien reçu ? Ton compte n'a peut-être pas encore d'adresse confirmée : l'administrateur de Foulée
peut remettre ton mot de passe. <a href="/mot-de-passe-oublie">Redemander un code</a>.</p>""", status=status)


def signup_page(code: str = "", message: str = "", values: dict | None = None, status: int = 200, *,
                invitation: dict | None = None, age: bool = False) -> HTMLResponse:
    """`invitation` : ce qu'ouvre le code du lien (store.invitation_kind), pour dire qui invite. `age` : il manque
    l'e-mail du parent ; c'est dit à côté de la case, car en haut de la page on ne voyait pas de quoi il s'agissait."""
    v = values or {}
    if invitation and invitation["coach"]:
        hello = f"<b>{esc(invitation['coach'])}</b> t'invite dans son groupe sur Foulée."
    elif invitation and invitation["role"] == "coach":
        hello = "Le club t'invite sur Foulée, comme coach."
    elif invitation:
        hello = "Le club t'invite sur Foulée. Tu choisiras ton coach juste après."
    else:
        hello = ""
    checked = "checked" if v.get("moins15") else ""
    age_error = (f"""<p class="msg" id="erreur-age" role="alert" style="margin-top:16px">Tu as coché « J'ai moins de {MINOR_AGE} ans » : indique l'e-mail
d'un parent juste en dessous. Tu as {MINOR_AGE} ans ou plus ? Décoche la case. Puis retape ton mot de passe.</p>""" if age else "")
    return page("Inscription", f"""<div class="card"><h1>Créer mon compte</h1>
{f'<p class="msg ok">{hello}</p>' if hello else '<p class="hint">Avec le code que t\'a donné ton coach ou le club.</p>'}
{f'<p class="msg">{esc(message)}</p>' if message else ''}
<form method="post" action="/inscription">
<label>Code d'inscription<input type="text" name="code" value="{esc(code)}" autocapitalize="characters" required></label>
<label>Prénom et nom (vus par ton coach)<input type="text" name="nom" value="{esc(v.get('nom'))}" required></label>
<label>Ton adresse e-mail<input type="email" name="email" value="{esc(v.get('email'))}" autocomplete="email" autocapitalize="off" spellcheck="false" required></label>
<p class="hint field-hint">Un code à six chiffres y part pour la confirmer. Ensuite, Foulée t'y prévient quand ton coach
ajoute, modifie ou annule une séance, et quand il t'écrit (à couper quand tu veux, dans les réglages).</p>
<label>Identifiant<input type="text" name="identifiant" value="{esc(v.get('identifiant'))}" autocapitalize="off" autocomplete="username" spellcheck="false" data-propose></label>
<p class="hint field-hint">Foulée t'en propose un d'après ton nom : garde-le, ou change-le. Tu pourras aussi te connecter
avec ton e-mail.</p>
<label>Mot de passe (10 caractères au moins)<input type="password" name="mot_de_passe" autocomplete="new-password" required></label>
<label>Le même, pour confirmer<input type="password" name="mot_de_passe2" autocomplete="new-password" required></label>
{age_error}<label class="check"><input type="checkbox" name="moins15" value="1" {checked}>
<span>J'ai moins de {MINOR_AGE} ans</span></label>
<div id="parent" {'' if checked else 'hidden'}><label>E-mail d'un parent : il recevra un lien pour donner son accord ; ton compte
s'ouvrira dès qu'il aura cliqué<input type="email" name="parent" value="{esc(v.get('parent'))}" required {'' if checked else 'disabled'}></label></div>
<label class="check"><input type="checkbox" name="conditions" value="1" {"checked" if v.get("conditions") else ""} required>
<span>J'ai lu et j'accepte les <a href="{site_url('/conditions')}" target="_blank">conditions d'utilisation</a> et la
<a href="{site_url('/confidentialite')}" target="_blank">politique de confidentialité</a>.</span></label>
<button class="primary" type="submit">Créer mon compte</button></form></div>
<p class="hint">Déjà un compte ? <a href="/connexion">Connexion</a>.</p>""", script=ONCE + PROPOSE + MINOR, status=status)


def verify_page(token: str, address: str, code: str, message: str = "", status: int = 200, *, sent: bool = False) -> HTMLResponse:
    """Inscription, deuxième temps : le code reçu par e-mail. Le compte n'existe qu'une fois l'adresse confirmée."""
    note = (f'<p class="msg">{esc(message)}</p>' if message
            else '<p class="msg ok">Nouveau code envoyé : seul le dernier compte.</p>' if sent else "")
    return page("Inscription", f"""<div class="card"><h1>Vérifie ton e-mail</h1>
<p>Un code à six chiffres vient de partir à <b>{esc(address)}</b>. Tape-le ici pour créer ton compte.</p>
<p class="hint">Il vaut {store.SIGNUP_MINUTES} minutes. Rien reçu ? Regarde dans les indésirables (ou « Promotions »).</p>
{note}
<form method="post" action="/inscription/verifier"><input type="hidden" name="jeton" value="{esc(token)}">
<label>Code reçu par e-mail<input type="text" name="code_email" inputmode="numeric" autocomplete="one-time-code" maxlength="7" pattern="[0-9 ]*" required autofocus></label>
<button class="primary" type="submit">Créer mon compte</button></form>
<form method="post" action="/inscription/renvoyer"><input type="hidden" name="jeton" value="{esc(token)}">
<button type="submit">Renvoyer un code</button></form></div>
<p class="hint">Mauvaise adresse ? <a href="/inscription?code={quote(code)}">Recommence l'inscription</a>.</p>""", status=status)


def parent_page(row, token: str, done: bool = False) -> HTMLResponse:
    if row is None:
        return page("Accord parental", '<div class="card"><h1>Lien inconnu</h1><p>Ce lien a expiré ou a déjà été '
                    'remplacé. Demande à ton enfant de refaire son inscription.</p></div>', status=404)
    if done or row["accepte_le"]:
        return page("Accord parental", f"""<div class="card"><h1>Merci</h1><p class="msg ok">Le compte de
<b>{esc(row['nom'])}</b> est ouvert.</p><p>Il peut se connecter sur Foulée avec son identifiant
« {esc(row['identifiant'])} ». Pour refermer le compte, écris au club ou à l'administrateur de Foulée.</p></div>""")
    return page("Accord parental", f"""<div class="card"><h1>Accord parental</h1>
<p><b>{esc(row['nom'])}</b> a créé un compte sur Foulée, l'outil d'entraînement du club, et indiqué avoir moins de
{MINOR_AGE} ans. La loi demande l'accord d'un parent.</p>
<p>Foulée affiche ses séances et, s'il relie sa montre Garmin, ses données d'activité et de santé (sommeil, fréquence
cardiaque…). Son coach voit ce que ton enfant choisit de partager. Rien n'est vendu ni montré à d'autres.</p>
<p class="hint">Détails : <a href="{site_url('/confidentialite')}" target="_blank">politique de confidentialité</a>.</p>
<form method="post" action="/accord-parent"><input type="hidden" name="jeton" value="{esc(token)}">
<button class="primary" type="submit">J'accepte que mon enfant utilise Foulée</button></form></div>""")


def recap_page(key: str, done: bool | None = None) -> HTMLResponse:
    """Le lien en bas du récap du dimanche ; ``done`` : la demande est arrivée, et la clé était la bonne ou non."""
    if done:
        body = """<h1>C'est fait</h1><p>Tu ne recevras plus le récap du dimanche.</p>
<p class="hint">Tu changes d'avis ? Il se recoche dans Foulée : Réglages → Club et coach → Notifications.</p>"""
    elif done is False:
        body = """<h1>Lien inconnu</h1><p>Ce lien n'est plus bon. Le récap du dimanche se décoche dans Foulée : Réglages → Club et
coach → Notifications.</p>"""
    else:
        body = f"""<h1>Le récap du dimanche</h1><form method="post" action="/recap/arret?c={quote(key)}" id="arret">
<button class="primary">Arrêter le récap</button></form>"""
    script = '<script>document.getElementById("arret").submit();</script>' if done is None else ""
    return page("Le récap du dimanche", f'<div class="card">{body}</div>', script=script, status=404 if done is False else 200)


COROS_MARK = '<img src="/static/img/marques/coros-petit.png" alt="" height="26" style="vertical-align:-5px;margin-right:9px">'


def coros_page(result: dict, back: str | None) -> HTMLResponse:
    """Au retour de COROS : reliée ou non. ``back`` : où continuer dans Foulée, si ce navigateur y a son compte et que rien d'autre ne
    l'attend ; sinon, il revient de lui-même dans la fenêtre d'où il est parti."""
    back = f'<a class="btn primary" href="{esc(back)}">Revenir dans Foulée</a>' if back else \
        '<p class="hint">Tu peux fermer cette page et revenir dans Foulée.</p>'
    return page(result["titre"], f"""<div class="card"><h1>{COROS_MARK}{esc(result["titre"])}</h1>
<p class="msg{' ok' if result['ok'] else ''}">{esc(result["texte"])}</p>{back}</div>""", status=200 if result["ok"] else 400)


def coros_confirm_page(name: str, state: str, code: str) -> HTMLResponse:
    """Ce navigateur n'est pas connecté au compte qui a demandé la liaison : on dit lequel, et on attend un oui."""
    return page("Relier cette montre COROS ?", f"""<div class="card"><h1>{COROS_MARK}Relier cette montre COROS ?</h1>
<p>Ses séances, ses nuits et sa fréquence cardiaque iront dans le compte Foulée de <b>{esc(name)}</b>.</p>
<form method="post" action="/coros/retour"><input type="hidden" name="state" value="{esc(state)}">
<input type="hidden" name="code" value="{esc(code)}"><button class="primary" type="submit">Oui, c'est mon compte</button></form>
<p class="hint">Ce n'est pas le tien ? Ferme cette page : rien n'est relié.</p></div>""")


def closed_signup_page() -> HTMLResponse:
    return page("Inscription", """<div class="card"><h1>Inscriptions fermées</h1><p>Le club n'ouvre pas de nouveaux
comptes pour l'instant. Vois avec ton coach ou le club.</p></div>
<p class="hint">Déjà un compte ? <a href="/connexion">Connexion</a>.</p>""", status=403)


def maintenance_text() -> str:
    return (service_settings()["message_maintenance"]
            or "Foulée en ligne est en maintenance : reviens dans un moment. Les données de ta montre arrivent quand même.")
