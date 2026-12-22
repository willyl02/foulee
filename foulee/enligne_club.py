"""Les réglages du club diffusés aux comptes de Foulée en ligne : l'application partenaire, les sites, le club et ses
logos, fusionnés avec ceux de chacun ou à leur place."""

from __future__ import annotations

from .enligne_pages import service_settings
from .relais import espaces, store

CLUB_SETTINGS = ("partenaire", "sites_externes", "club")
CLUB_FOLDERS = ("logos", "sites-logos")


def club_source() -> int | None:
    """Le compte modèle : l'administrateur (son application partenaire, ses sites externes, son club, ses logos)."""
    with store.session() as conn:
        row = conn.execute("SELECT id FROM comptes WHERE admin = 1 AND actif = 1 ORDER BY id LIMIT 1").fetchone()
    return row["id"] if row else None


def club_settings(source: int, parts: list[str] | None = None) -> dict:
    """Les réglages du club du compte modèle, limités à ce que l'administrateur diffuse (``parts`` : service.SHARED ;
    « logos » se lit dans apply_club)."""
    from . import db

    if not espaces.exists(source):
        return {}
    parts = service_settings()["diffusion"] if parts is None else parts
    with espaces.using(source), db.session(readonly=True) as conn:
        settings = db.get_settings(conn)
    values = {key: settings.get(key) for key in CLUB_SETTINGS if key in parts and settings.get(key)}
    if isinstance(values.get("club"), dict):  # le club, pas la licence de l'administrateur
        values["club"] = {k: v for k, v in values["club"].items() if k != "licence"}
    return values


def _site_key(address) -> str:
    """Une adresse de site, pour reconnaître le même site chez deux comptes (https, www et / final mis à part)."""
    text = str(address or "").strip().lower().rstrip("/")
    for prefix in ("https://", "http://", "www."):
        text = text.removeprefix(prefix)
    return text


def merge_sites(mine, club) -> tuple[list[dict], dict[str, str]]:
    """Les sites du club ajoutés à ceux du compte, sans rien lui retirer : un site déjà là (même adresse) prend le nom
    du club et garde sa place ; les autres arrivent à la suite, sous un identifiant libre (8 sites au plus). Renvoie
    aussi, pour chaque site du club, l'identifiant qu'il a chez le compte (pour son logo)."""
    from . import partenaire

    result = [dict(site) for site in (mine or [])]
    mapping: dict[str, str] = {}
    for site in club or []:
        same = next((s for s in result if _site_key(s.get("adresse")) == _site_key(site.get("adresse"))), None)
        if same is not None:
            same["nom"] = site["nom"]
            mapping[site["id"]] = same["id"]
            continue
        if len(result) >= partenaire.MAX_SITES:
            continue
        taken, new_id, counter = {s["id"] for s in result}, site["id"], 1
        while new_id in taken:
            new_id, counter = f"s{counter}", counter + 1
        result.append({**site, "id": new_id})
        mapping[site["id"]] = new_id
    return result, mapping


def _read_logos(path) -> dict:
    import json

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def merge_logos(source: int, target: int, sites: dict[str, str], logos: set[str] | None = None,
                overwrite: bool = False) -> None:
    """La logothèque du club portée chez le compte. ``logos`` : les logos importés choisis (None : tous).

    Fusion : ils arrivent à côté des siens (renumérotés s'il le faut, un même fichier n'entre qu'une fois), les choix du
    club (club, application partenaire, sites du club) s'appliquent quand leur logo fait partie de l'envoi, ceux du
    compte pour ses propres sites restent, et sa case « Accueil » ne bouge pas. Écraser : sa logothèque devient celle
    envoyée (ses logos importés partent)."""
    import json
    import shutil

    origin, dest = espaces.folder(source) / "logos", espaces.folder(target) / "logos"
    if origin.is_dir():
        dest.mkdir(parents=True, exist_ok=True)
        club, mine = _read_logos(origin / "logos.json"), _read_logos(dest / "logos.json")
        if overwrite:
            for item in mine.get("importes") or []:
                if isinstance(item, dict):
                    (dest / f"{item.get('id')}.png").unlink(missing_ok=True)
            mine = {"accueil": club.get("accueil", True)}
        imported = [dict(x) for x in mine.get("importes") or [] if isinstance(x, dict)]
        used = {str(x.get("id")) for x in imported}
        sent = {str(x.get("id")) for x in club.get("importes") or [] if isinstance(x, dict)}
        renamed: dict[str, str] = {}
        for item in club.get("importes") or []:
            if not isinstance(item, dict) or not (origin / f"{item.get('id')}.png").exists():
                continue
            if logos is not None and str(item["id"]) not in logos:
                continue
            same = next((x for x in imported if item.get("empreinte") and x.get("empreinte") == item.get("empreinte")), None)
            if same is not None:
                renamed[str(item["id"])] = str(same["id"])
                continue
            number = 1
            while f"u{number}" in used:
                number += 1
            new_id = f"u{number}"
            used.add(new_id)
            shutil.copyfile(origin / f"{item['id']}.png", dest / f"{new_id}.png")
            imported.append({**item, "id": new_id})
            renamed[str(item["id"])] = new_id

        def carried(logo):     # un logo livré avec Foulée, ou un logo importé qui fait partie de l'envoi
            if not isinstance(logo, str):
                return None
            return renamed.get(logo) if logo in sent else logo

        state = {**mine, "importes": imported}
        for use in ("club", "partenaire"):
            if (logo := carried(club.get(use))) is not None:
                state[use] = logo
        own_sites = dict(mine.get("sites") or {}) if isinstance(mine.get("sites"), dict) else {}
        for site_id, logo in (club.get("sites") or {}).items() if isinstance(club.get("sites"), dict) else ():
            if site_id in sites and (logo := carried(logo)) is not None:
                own_sites[sites[site_id]] = logo
        state["sites"] = own_sites
        state["accueil"] = mine["accueil"] if "accueil" in mine else club.get("accueil", True)
        tmp = dest / "logos.json.tmp"
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(dest / "logos.json")
    origin, dest = espaces.folder(source) / "sites-logos", espaces.folder(target) / "sites-logos"
    if origin.is_dir():      # les logos d'avant la logothèque : l'application partenaire et les sites du club
        dest.mkdir(parents=True, exist_ok=True)
        for path in origin.glob("*.png"):
            name = "partenaire" if path.stem == "partenaire" else sites.get(path.stem)
            if name:
                shutil.copyfile(path, dest / f"{name}.png")


MODES = ("fusion", "ecraser")

CLUB_FIELDS = {"actif": "Fait partie du club", "nom": "Nom du club", "numero": "Numéro FFA du club",
               "president": "Président(e)", "adresse": "Adresse", "code_postal": "Code postal", "ville": "Ville",
               "telephone": "Téléphone", "email": "E-mail", "site": "Site du club", "page": "Page athle.fr"}


def apply_club(conn, target: int, source: int, values: dict | None = None, parts: list[str] | None = None, *,
               mode: str = "fusion", sites: list[str] | None = None, logos: list[str] | None = None,
               champs: list[str] | None = None) -> bool:
    """Porte les réglages du club du compte modèle chez le compte ``target`` (connexion ouverte sur sa base) : ce que
    l'administrateur diffuse parmi application partenaire, sites externes, club, logos ; ``sites`` et ``logos``
    limitent l'envoi à ceux choisis (None : tous, ou le choix gardé pour les nouveaux comptes).

    « fusion » (par défaut) : les sites du club s'ajoutent aux siens, le club et l'application partenaire complètent
    les siens, les logos rejoignent sa logothèque. « ecraser » : ces réglages deviennent ceux du club (sa licence
    reste la sienne). Renvoie False s'il n'y a rien à porter."""
    from . import db

    if target == source:
        return False
    chosen = service_settings().get("diffusion_choix") or {}
    sites = chosen.get("sites") if sites is None else sites
    logos = chosen.get("logos") if logos is None else logos
    champs = chosen.get("champs") if champs is None else champs
    parts = service_settings()["diffusion"] if parts is None else parts
    values = club_settings(source, parts) if values is None else dict(values)
    if sites is not None and isinstance(values.get("sites_externes"), list):
        values["sites_externes"] = [x for x in values["sites_externes"] if x.get("id") in set(sites)]
    if champs is not None and isinstance(values.get("club"), dict):   # seulement les infos du club choisies
        values["club"] = {k: v for k, v in values["club"].items() if k in set(champs)}
        if not values["club"]:
            values.pop("club")
    logos_on = "logos" in parts and any((espaces.folder(source) / name).is_dir() for name in CLUB_FOLDERS)
    if not values and not logos_on:
        return False
    overwrite = mode == "ecraser"
    current = db.get_settings(conn)
    mapping: dict[str, str] = {}
    if "sites_externes" not in values and logos_on:  # les logos seuls : ceux des sites que le compte a déjà
        club_sites = club_settings(source, ["sites_externes"]).get("sites_externes")
        _, found = merge_sites(current.get("sites_externes"), club_sites)
        own = {x["id"] for x in current.get("sites_externes") or []}
        mapping = {k: v for k, v in found.items() if v in own}
    for key, value in values.items():
        mine = current.get(key)
        if key == "club":
            mine = mine if isinstance(mine, dict) else {}
            base = {} if overwrite and champs is None else mine     # écraser une seule info : les autres restent
            value = {**base, **value, **({"licence": mine["licence"]} if mine.get("licence") else {})}
        elif key == "partenaire" and isinstance(mine, dict) and isinstance(value, dict) and not overwrite:
            value = {**mine, **value}
        elif key == "sites_externes":
            if overwrite:
                mapping = {x["id"]: x["id"] for x in value}
            else:
                value, mapping = merge_sites(mine, value)
        db.set_setting(conn, key, value)
    if logos_on:
        merge_logos(source, target, mapping, None if logos is None else set(logos), overwrite)
    db.set_meta(conn, "club_modele", store.now())
    return True


def retire_club(conn, target: int, source: int, part: str, *, sites: list[str] | None = None,
                logos: list[str] | None = None, champs: list[str] | None = None) -> bool:
    """Retire du compte ``target`` ce que le club lui avait donné : l'application partenaire (si c'est celle de
    l'administrateur, même adresse), les sites choisis (reconnus à leur adresse), les infos du club choisies, les logos
    choisis (reconnus à leur fichier). ``None`` : tous ceux de l'administrateur. Ce que le compte a ajouté lui-même
    reste. Renvoie True si quelque chose a changé."""
    import json

    from . import db

    if target == source:
        return False
    current = db.get_settings(conn)
    model = club_settings(source, [part]) if part != "logos" else {}
    changed = False
    state_path = espaces.folder(target) / "logos" / "logos.json"
    state = _read_logos(state_path)
    if part == "partenaire":
        mine, theirs = current.get("partenaire"), model.get("partenaire")
        if isinstance(mine, dict) and isinstance(theirs, dict) and _site_key(mine.get("adresse")) == _site_key(theirs.get("adresse")):
            conn.execute("DELETE FROM settings WHERE key = 'partenaire'")
            state.pop("partenaire", None)
            changed = True
    elif part == "sites_externes":
        wanted = [x for x in model.get("sites_externes") or [] if sites is None or x.get("id") in set(sites)]
        keys = {_site_key(x.get("adresse")) for x in wanted}
        mine = current.get("sites_externes") or []
        kept = [x for x in mine if _site_key(x.get("adresse")) not in keys]
        if len(kept) != len(mine):
            gone = {x["id"] for x in mine} - {x["id"] for x in kept}
            db.set_setting(conn, "sites_externes", kept)
            if isinstance(state.get("sites"), dict):
                state["sites"] = {k: v for k, v in state["sites"].items() if k not in gone}
            changed = True
    elif part == "club":
        mine = current.get("club")
        if isinstance(mine, dict):
            fields = [f for f in (champs if champs is not None else CLUB_FIELDS) if f in CLUB_FIELDS]
            value = {**mine, **{f: (False if f == "actif" else "") for f in fields}}
            if value != mine:
                db.set_setting(conn, "club", value)
                changed = True
    elif part == "logos":
        club_state = _read_logos(espaces.folder(source) / "logos" / "logos.json")
        prints = {x.get("empreinte") for x in club_state.get("importes") or []
                  if isinstance(x, dict) and x.get("empreinte") and (logos is None or str(x.get("id")) in set(logos))}
        gone = [x for x in state.get("importes") or [] if isinstance(x, dict) and x.get("empreinte") in prints]
        if gone:
            ids = {str(x["id"]) for x in gone}
            state["importes"] = [x for x in state["importes"] if str(x.get("id")) not in ids]
            for use in ("club", "partenaire"):
                if state.get(use) in ids:
                    state.pop(use)
            if isinstance(state.get("sites"), dict):
                state["sites"] = {k: v for k, v in state["sites"].items() if v not in ids}
            for logo in ids:
                (state_path.parent / f"{logo}.png").unlink(missing_ok=True)
            changed = True
    if changed and state_path.exists():
        tmp = state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(state_path)
    return changed


def club_material(source: int) -> dict:
    """Pour la carte « Réglages du club pour tous » : ce que l'administrateur peut diffuser, tel qu'il l'a réglé dans
    son propre Foulée en ligne (application partenaire, sites, club, logos importés et livrés)."""
    from . import db, logotheque

    out: dict = {"partenaire": None, "sites": [], "club": None, "champs": [], "logos": [], "choix": {}}
    if not espaces.exists(source):
        return out
    with espaces.using(source):
        with db.session(readonly=True) as conn:
            settings = db.get_settings(conn)
        listing = logotheque.listing()
    partner = settings.get("partenaire")
    if isinstance(partner, dict) and partner.get("nom"):
        out["partenaire"] = {"nom": partner.get("nom"), "adresse": partner.get("adresse"), "actif": bool(partner.get("actif"))}
    out["sites"] = [{"id": x.get("id"), "nom": x.get("nom"), "adresse": x.get("adresse")}
                    for x in settings.get("sites_externes") or [] if isinstance(x, dict)]
    club = settings.get("club")
    if isinstance(club, dict) and (club.get("nom") or club.get("adresse")):
        out["club"] = {"nom": club.get("nom"), "ville": club.get("ville") or club.get("adresse")}
        out["champs"] = [{"id": key, "nom": label, "valeur": ("oui" if club.get(key) else "non") if key == "actif"
                          else club.get(key) or ""} for key, label in CLUB_FIELDS.items()
                         if key == "actif" or club.get(key)]
    out["logos"] = [{"id": x["id"], "nom": x["nom"], "integre": x["integre"], "v": x.get("v")} for x in listing["logos"]]
    out["choix"] = {"club": listing.get("club"), "partenaire": listing.get("partenaire"), "sites": listing.get("sites") or {}}
    return out
