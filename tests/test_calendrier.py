"""Calendrier d'entraînement (lien iCal) : lecture du calendrier publié par Garmin Connect (ou d'un autre agenda),
séances prévues face aux séances faites, vue « Calendrier », « Ta semaine », pastille, et un lien qui ne sort jamais
(il donne le calendrier à quiconque le connaît)."""

import datetime as dt
import json
import logging

import pytest
from fake_calendar import TOKEN, FakeCalendar, garmin_feed
from fastapi.testclient import TestClient

from foulee import calendrier, db, sync, utilisateurs, vault, views, web

WRITE = {"X-Foulee": "1"}
TODAY = dt.date.today()


def day(offset: int) -> dt.date:
    return TODAY + dt.timedelta(days=offset)


@pytest.fixture(autouse=True)
def same_day():
    """La suite dure plusieurs minutes : commencée avant minuit, elle compterait encore depuis la veille."""
    global TODAY
    TODAY = dt.date.today()


def add_activity(conn, ident: str, when: dt.date, sport: str = "course", name: str | None = None) -> None:
    conn.execute("INSERT INTO activities(id, source, source_id, start_local, date, sport, name, distance_m, duration_s) "
                 "VALUES (?, 'garmin', ?, ?, ?, ?, ?, 8000, 2700)",
                 (ident, ident, f"{when.isoformat()} 08:00:00", when.isoformat(), sport, name or f"Séance {ident}"))


@pytest.fixture
def calendar():
    with FakeCalendar(garmin_feed(TODAY)) as fake:
        yield fake


def link(http: TestClient, fake: FakeCalendar):
    res = http.put("/api/calendrier", json={"lien": f"  {fake.link}  "}, headers=WRITE)
    assert res.status_code == 200, res.text
    return res.json()


def secret_free(*texts) -> bool:
    return all(TOKEN not in (t if isinstance(t, str) else json.dumps(t, ensure_ascii=False)) for t in texts)


# ------------------------------------------------------------------ lecture
GOOGLE = "\n".join([
    "BEGIN:VCALENDAR", "PRODID:-//Google Inc//Google Calendar 70.9054//EN", "X-WR-CALNAME:Club",
    "X-WR-TIMEZONE:Europe/Paris",
    "BEGIN:VTIMEZONE", "TZID:Europe/Paris", "BEGIN:STANDARD", "DTSTART:19701025T030000", "TZOFFSETFROM:+0200",
    "TZOFFSETTO:+0100", "END:STANDARD", "END:VTIMEZONE",
    "BEGIN:VEVENT", "DTSTART:20261110T170000Z", "DTEND:20261110T180000Z", "RRULE:FREQ=WEEKLY;BYDAY=TU,TH;COUNT=6",
    "EXDATE;TZID=Europe/Paris:20261112T180000", "UID:serie", "SUMMARY:Renfo du club",
    "BEGIN:VALARM", "TRIGGER:-PT30M", "ACTION:DISPLAY", "DESCRIPTION:Rappel", "END:VALARM", "END:VEVENT",
    "BEGIN:VEVENT", "DTSTART:20261119T180000Z", "DURATION:PT1H30M", "RECURRENCE-ID:20261119T170000Z", "UID:serie",
    "SUMMARY:Renfo du club (décalé)", "END:VEVENT",
    "BEGIN:VEVENT", "DTSTART;VALUE=DATE:20261220", "DTEND;VALUE=DATE:20261223", "UID:v", "SUMMARY:Vacances",
    "END:VEVENT",
    "BEGIN:VEVENT", "DTSTART;VALUE=DATE:20261231", "UID:c", "SUMMARY:Corrida de la Saint-Sylvestre",
    "DESCRIPTION:<b>Départ</b> 18 h<br>Dossards sur place &amp; vestiaires", "END:VEVENT",
    "BEGIN:VEVENT", "DTSTART;VALUE=DATE:20261201", "UID:x", "SUMMARY:Annulé", "STATUS:CANCELLED", "END:VEVENT",
    "BEGIN:VEVENT", "DTSTART;VALUE=DATE:20261204", "UID:m", "RRULE:FREQ=MONTHLY;BYDAY=-1FR;COUNT=3",
    "SUMMARY:Sortie longue du club", "END:VEVENT",
    "END:VCALENDAR"])


def test_garmin_feed_is_read_as_published():
    events, info = calendrier.parse_feed(garmin_feed(TODAY), TODAY)
    assert info == {"nom": None, "garmin": True}
    titles = [e["title"] for e in events]
    assert titles[2] == "Renforcement musculaire : gainage et PPG pour les coureurs qui veulent tenir la distance"
    workout = events[1]
    assert workout["start"] == day(1) and workout["all_day"]
    assert workout["description"] == "Échauffement 20 min, puis 10 × 400 m à 100 % VMA\nRécupération 1 min 30"
    race = events[3]
    assert race["start"] == dt.datetime.combine(day(12), dt.time(9, 30))  # l'heure affichée par Garmin, telle quelle
    assert race["location"] == "Saint-Rémy, France" and not race["all_day"]
    assert [calendrier.classify(e) for e in events] == [("seance", "course"), ("seance", "course"),
                                                        ("seance", "renfo"), ("course", "course")]
    # Une course sans heure ni lieu se reconnaît à son nom ; les séances d'un plan Garmin Coach, jamais
    garmin = {"all_day": True, "garmin": True}
    assert calendrier.classify({**garmin, "title": "Semi-marathon de Boulogne"}) == ("course", "course")
    assert calendrier.classify({**garmin, "title": "Course de base"}) == ("seance", "course")
    assert calendrier.classify({**garmin, "title": "Allure marathon 3 × 5 km"}) == ("seance", "course")
    assert calendrier.classify({**garmin, "title": "Strength Workout"}) == ("seance", "renfo")
    assert calendrier.classify({**garmin, "title": "Indoor Cycling"}) == ("seance", "velo")


def test_other_agendas_recurrences_and_time_zones():
    events = calendrier.parse(GOOGLE, dt.date(2026, 11, 12))
    by_title = {}
    for e in events:
        by_title.setdefault(e["title"], []).append(e)
    # 18 h à Paris (17 h UTC), mardis et jeudis, sauf le 12 (EXDATE) et le 19 déplacé (RECURRENCE-ID)
    assert [e["start"] for e in by_title["Renfo du club"]] == [
        dt.datetime(2026, 11, 10, 18), dt.datetime(2026, 11, 17, 18), dt.datetime(2026, 11, 24, 18),
        dt.datetime(2026, 11, 26, 18)]
    moved = by_title["Renfo du club (décalé)"][0]
    assert moved["start"] == dt.datetime(2026, 11, 19, 19) and moved["end"] == dt.datetime(2026, 11, 19, 20, 30)
    assert "Annulé" not in by_title and "Rappel" not in json.dumps([e["description"] for e in events])
    assert [e["start"] for e in by_title["Sortie longue du club"]] == [
        dt.date(2026, 12, 25), dt.date(2027, 1, 29), dt.date(2027, 2, 26)]  # dernier vendredi du mois
    holidays = by_title["Vacances"][0]
    assert calendrier.classify(holidays) == ("autre", None) and calendrier._end(holidays) == "2026-12-22"
    race = by_title["Corrida de la Saint-Sylvestre"][0]
    assert calendrier.classify(race) == ("course", "course")
    assert race["description"] == "Départ 18 h\nDossards sur place & vestiaires"  # HTML de Google : texte simple
    assert calendrier.classify({"title": "Footing 10 km", "all_day": True}) == ("seance", "course")
    assert calendrier.classify({"title": "Sortie vélo 2 h", "all_day": True}) == ("seance", "velo")
    assert calendrier.classify({"title": "Triathlon de Nice", "all_day": True}) == ("course", None)
    assert calendrier.classify({"title": "Dentiste", "all_day": False}) == ("autre", None)
    assert calendrier.classify({"title": "Développé couché", "all_day": True}) == ("autre", None)


def test_links_are_cleaned_and_only_ever_shown_masked():
    assert calendrier.clean_url(f" webcal://connect.garmin.com/modern/calendar/export/{TOKEN} ") == \
        f"https://connect.garmin.com/modern/calendar/export/{TOKEN}"
    for wrong in ("", "connect.garmin.com/calendar", "ftp://exemple.fr/a.ics", "https://a b.fr/x.ics"):
        with pytest.raises(ValueError):
            calendrier.clean_url(wrong)
    shown = calendrier.masked(f"https://connect.garmin.com/modern/calendar/export/{TOKEN}")
    assert shown == f"connect.garmin.com/…{TOKEN[-4:]}" and TOKEN not in shown


def test_errors_never_repeat_the_link(calendar):
    calendar.status = 404
    with pytest.raises(calendrier.CalendarError) as gone:
        calendrier.fetch(calendar.link)
    assert gone.value.access_refused and "annulée" in str(gone.value) and TOKEN not in str(gone.value)
    calendar.status, calendar.body = 200, "<html>pas un agenda</html>"
    with pytest.raises(calendrier.CalendarError) as wrong:
        calendrier.fetch(calendar.link)
    assert "iCal" in str(wrong.value) and not wrong.value.access_refused
    with pytest.raises(calendrier.CalendarError) as down:
        calendrier.fetch(f"http://127.0.0.1:9/modern/calendar/export/{TOKEN}")
    assert "injoignable" in str(down.value) and TOKEN not in str(down.value)
    assert down.value.__suppress_context__  # le message d'origine (avec l'adresse) n'est jamais montré


# ------------------------------------------------------------- prévu et fait
def test_history_is_kept_and_the_future_replaced():
    with db.session() as conn:
        calendrier.store(conn, calendrier.parse(garmin_feed(day(-3)), day(-3)), today=day(-3))
        # Trois jours plus tard : Garmin ne publie plus le passé, Foulée le garde
        feed = calendrier.parse(garmin_feed(TODAY), TODAY)
        summary = calendrier.store(conn, feed, today=TODAY)
        rows = conn.execute("SELECT date, title FROM calendar_events ORDER BY date, title").fetchall()
    dates = [r["date"] for r in rows]
    assert day(-3).isoformat() in dates and day(-2).isoformat() in dates  # le passé lu il y a trois jours
    assert summary == {"evenements": 4, "a_venir": 4, "courses": 1}
    # Tout ce qui vient a été remplacé : la course lue il y a trois jours (à J+9) a laissé place à la nouvelle
    assert day(9).isoformat() not in dates
    assert [r["date"] for r in rows if r["title"] == "10 km de la Vallée"] == [day(12).isoformat()]


def follow(conn, ident: str, when: dt.date, title: str, sport: str = "course", source: str | None = None) -> None:
    """Une activité faite en suivant l'entraînement ``title`` sur la montre."""
    from foulee.garmin import seances

    add_activity(conn, ident, when, sport, f"Saint-Aubin - {title}")
    seances.ensure_table(conn)
    workout = {"workoutName": title, "sportType": {"sportTypeKey": "strength_training" if sport == "renfo" else "running"},
               "workoutSegments": [], **({"_source": source} if source else {})}
    seances._store(conn, seances.followed_key(ident), 200, workout)


def test_days_without_a_reading_are_filled_from_the_sessions_followed():
    """Une sauvegarde de douze jours remise en place : Garmin ne redonne pas les séances prévues entre-temps, l'activité
    faite en les suivant garde leur nom."""
    def plan_of(days):
        return "\r\n".join(["BEGIN:VCALENDAR", "PRODID:-//Garmin Connect//ICalProvider 1.0//EN",
                            *[line for i, (d, title) in enumerate(days) for line in
                              ("BEGIN:VEVENT", f"UID:20261209T16332{i}Z-17851940{i}@172.0.0.1",
                               f"DTSTART;VALUE=DATE:{day(d):%Y%m%d}", f"SUMMARY:{title}", "END:VEVENT")],
                            "END:VCALENDAR"])

    with db.session() as conn:
        old = plan_of([(-12, "S6-4 Endurance"), (-11, "S6-5 Endurance"), (-10, "S6-6 Vitesse"), (-8, "S6-9 Sortie longue"),
                       (-7, "Renforcement S7-1")])
        calendrier.store(conn, calendrier.parse(old, day(-12)), today=day(-12))
        conn.execute("UPDATE calendar_events SET fetched_at = ?", (f"{day(-12).isoformat()} 17:28:49",))
        follow(conn, "garmin:1", day(-11), "S6-5 Endurance")
        follow(conn, "garmin:2", day(-8), "S6-6 Vitesse")                       # déplacée de J-10 à J-8
        follow(conn, "garmin:3", day(-7), "Renforcement S7-1", "renfo")
        follow(conn, "garmin:4", day(-6), "S7-2 Seuil")                         # jamais lue
        follow(conn, "garmin:5", day(-5), "Balade", source="intervalles")       # rien ne dit qu'elle était prévue
        add_activity(conn, "garmin:6", day(-4), "course", "Footing libre")
        feed = calendrier.parse_feed(plan_of([(0, "S8-2 Seuil"), (1, "S8-5 Endurance")]), TODAY)
        for _ in range(3):  # à chaque lecture, sans rien doubler
            calendrier.apply(conn, *feed)
        items = {(p["date"], p["titre"]): p for p in calendrier.plan(conn, day(-12), day(-1))}
        assert {k: p["statut"] for k, p in items.items()} == {
            (day(-12).isoformat(), "S6-4 Endurance"): "manque",
            (day(-11).isoformat(), "S6-5 Endurance"): "fait",
            (day(-8).isoformat(), "S6-6 Vitesse"): "fait",
            (day(-8).isoformat(), "S6-9 Sortie longue"): "manque",
            (day(-7).isoformat(), "Renforcement S7-1"): "fait",
            (day(-6).isoformat(), "S7-2 Seuil"): "fait"}
        assert items[(day(-8).isoformat(), "S6-6 Vitesse")]["seance_id"] == "garmin:2"
        # l'activité supprimée emporte la séance retrouvée grâce à elle
        conn.execute("DELETE FROM activities WHERE id = 'garmin:4'")
        calendrier.apply(conn, *feed)
        assert not conn.execute("SELECT 1 FROM calendar_events WHERE title = 'S7-2 Seuil'").fetchone()


def test_a_missed_session_can_be_removed():
    """Annulée dans Garmin après la dernière lecture, elle resterait barrée pour toujours."""
    def put(conn, title, offset, uid):
        return conn.execute(calendrier.INSERT, (day(offset).isoformat(), None, None, 1, title, None, None, "seance", "course",
                                                uid, db.now_iso())).lastrowid

    with db.session() as conn:
        db.set_meta(conn, "calendrier_info", json.dumps({"garmin": True}))
        missed, done, later = put(conn, "S6-8", -3, "a"), put(conn, "S6-9", -2, "b"), put(conn, "S7-1", 2, "c")
        coach = put(conn, "VMA (coach)", -4, "coach:3")
        add_activity(conn, "garmin:1", day(-2), "course", "Saint-Aubin - S6-9")
        conn.commit()
    with TestClient(web.create_app(), base_url="http://127.0.0.1:8765") as http:
        def shown():
            res = http.get("/api/calendrier", params={"start": day(-5).isoformat(), "end": day(5).isoformat()})
            return {p["id"]: bool(p.get("retirable")) for p in res.json()["evenements"]}

        assert shown() == {missed: True, done: False, later: False, coach: False}
        for ident in (done, later, coach, 9999):
            assert http.delete(f"/api/calendrier/evenements/{ident}", headers=WRITE).status_code == 400
        assert http.delete(f"/api/calendrier/evenements/{missed}", headers=WRITE).json()["retiree"]["titre"] == "S6-8"
        assert set(shown()) == {done, later, coach}
        # un autre agenda publie son passé : elle y reviendrait
        with db.session() as conn:
            db.set_meta(conn, "calendrier_info", json.dumps({"garmin": False}))
            again = put(conn, "S6-8", -3, "a")
            conn.commit()
        assert shown()[again] is False


def test_a_calendar_read_every_day_is_never_filled():
    """Une séance de la bibliothèque lancée sans être prévue reste « hors plan »."""
    feed = calendrier.parse_feed(garmin_feed(TODAY), TODAY)
    with db.session() as conn:
        db.set_meta(conn, "calendrier_lu_le", f"{day(-1).isoformat()} 21:00:00")
        follow(conn, "garmin:1", day(-1), "Séance libre")
        calendrier.apply(conn, *feed)
        assert not conn.execute("SELECT 1 FROM calendar_events WHERE date < ?", (TODAY.isoformat(),)).fetchone()
        # trois jours sans lecture, et l'activité n'arrive qu'après la reprise : le trou est retenu
        db.set_meta(conn, "calendrier_lu_le", f"{day(-4).isoformat()} 21:00:00")
        calendrier.apply(conn, *feed)
        follow(conn, "garmin:2", day(-2), "Séance du plan")
        calendrier.apply(conn, *feed)
        assert {r["title"] for r in conn.execute("SELECT title FROM calendar_events WHERE date < ?", (TODAY.isoformat(),))} \
            == {"Séance libre", "Séance du plan"}


def future_only(*sessions, prodid: str = "-//Garmin Connect//ICalProvider 1.0//EN") -> str:
    """Un calendrier qui ne publie que l'avenir : (numéro, jour, titre)."""
    return "\r\n".join(["BEGIN:VCALENDAR", f"PRODID:{prodid}", *[line for n, d, title in sessions for line in (
        "BEGIN:VEVENT", f"UID:20261227T041424Z-{n}@172.23.128.1" if "Garmin" in prodid else f"UID:{n}@club", f"DTSTART;VALUE=DATE:{d:%Y%m%d}",
        f"SUMMARY:{title}", "END:VEVENT")], "END:VCALENDAR"])


def test_a_session_deleted_today_in_garmin_leaves_foulee():
    """Supprimée dans Garmin Connect, la séance du jour restait dans Foulée malgré les synchros. Garmin publie toute la
    journée d'aujourd'hui, séances faites comprises : celle qui sort de son calendrier a été supprimée."""
    endurance, longue = (901, TODAY, "S8-8 Endurance"), (902, TODAY, "S8-9 Sortie longue")

    def read(conn, *sessions):
        calendrier.apply(conn, *calendrier.parse_feed(future_only(*sessions), TODAY))
        return {p["titre"]: p["statut"] for p in calendrier.plan(conn, TODAY, TODAY)}

    with db.session() as conn:
        assert len(read(conn, endurance, longue, (903, day(2), "S9-1"))) == 2
        assert read(conn, longue, (903, day(2), "S9-1")) == {"S8-9 Sortie longue": "aujourdhui"}
        # la même le soir, l'autre courue sous un nom qui ne dit rien : c'est celle qui reste au calendrier qui est faite
        read(conn, endurance, longue)
        add_activity(conn, "garmin:1", TODAY, name="Saint-Aubin Course à pied")
        assert read(conn, longue) == {"S8-9 Sortie longue": "fait"}
        # renommée dans Garmin : elle ne se dédouble pas
        assert read(conn, (902, TODAY, "S8-9 Sortie longue tranquille")) == {"S8-9 Sortie longue tranquille": "fait"}
    with db.session() as conn:
        conn.execute("DELETE FROM activities")
        read(conn, endurance)
        assert read(conn) == {}                                        # la dernière du calendrier aussi


def test_a_session_done_then_gone_from_garmin_stays():
    """Courue, elle garde son « fait » même si Garmin ne la montre plus ; reliée à la main aussi."""
    footing, seuil = (901, TODAY, "Footing 45 min"), (902, TODAY, "Seuil 3 × 8 min")
    with db.session() as conn:
        calendrier.store(conn, calendrier.parse(future_only(footing, seuil), TODAY), today=TODAY)
        add_activity(conn, "garmin:1", TODAY, name="Saint-Aubin - Footing 45 min")
        calendrier.store(conn, calendrier.parse(future_only((903, day(2), "S9-1")), TODAY), today=TODAY)
        assert [(p["titre"], p["statut"]) for p in calendrier.plan(conn, TODAY, TODAY)][:1] == [("Footing 45 min", "fait")]
        conn.execute("DELETE FROM calendar_events")
        calendrier.store(conn, calendrier.parse(future_only(footing, seuil), TODAY), today=TODAY)
        ident = conn.execute("SELECT id FROM calendar_events WHERE title LIKE 'Seuil%'").fetchone()[0]
        calendrier.set_links(conn, "garmin:1", [ident])                # mon choix : cette sortie répond au seuil
        calendrier.store(conn, calendrier.parse(future_only(footing), TODAY), today=TODAY)
        assert {p["titre"]: p["statut"] for p in calendrier.plan(conn, TODAY, TODAY)} == {
            "Footing 45 min": "aujourdhui", "Seuil 3 × 8 min": "fait"}


def test_another_agenda_may_drop_a_session_once_its_hour_is_past():
    """Rien ne dit que l'agenda du club publie sa journée entière : sa séance reste, pour dire ce soir « fait » ou « manqué »."""
    club = "-//Club//Agenda 1.0//FR"
    with db.session() as conn:
        def read(*sessions):
            calendrier.store(conn, calendrier.parse(future_only(*sessions, prodid=club), TODAY), today=TODAY)
            return [r[0] for r in conn.execute("SELECT title FROM calendar_events WHERE date = ?", (TODAY.isoformat(),))]

        assert read((1, TODAY, "Piste du mardi"), (2, day(3), "Côtes")) == ["Piste du mardi"]
        assert read((2, day(3), "Côtes")) == ["Piste du mardi"]        # ce soir, il ne donne plus que l'avenir
        assert read((1, TODAY, "Piste du mardi"), (2, day(3), "Côtes")) == ["Piste du mardi"]      # et pas en double


def test_a_session_moved_to_another_day_in_garmin_leaves_today():
    """Déplacée d'aujourd'hui à demain dans Garmin Connect : elle n'est plus qu'à demain (0.8.2b10)."""
    def ics(d):
        return d.strftime("%Y%m%d")

    with db.session() as conn:
        calendrier.store(conn, calendrier.parse(garmin_feed(TODAY), TODAY), today=TODAY)
        moved = garmin_feed(TODAY).replace(f"DTSTART;VALUE=DATE:{ics(TODAY)}", f"DTSTART;VALUE=DATE:{ics(day(1))}", 1)
        calendrier.store(conn, calendrier.parse(moved, TODAY), today=TODAY)
        rows = conn.execute("SELECT date FROM calendar_events WHERE title = 'Footing 45 min'").fetchall()
        assert [r["date"] for r in rows] == [day(1).isoformat()]
        # un nouvel identifiant (recréée plutôt que déplacée) : le même titre dans les jours qui viennent suffit
        calendrier.store(conn, calendrier.parse(garmin_feed(TODAY), TODAY), today=TODAY)
        recreated = garmin_feed(TODAY).replace(f"DTSTART;VALUE=DATE:{ics(TODAY)}", f"DTSTART;VALUE=DATE:{ics(day(2))}", 1) \
            .replace("UID:w1-garmin", "UID:w9-garmin")
        calendrier.store(conn, calendrier.parse(recreated, TODAY), today=TODAY)
        rows = conn.execute("SELECT date FROM calendar_events WHERE title = 'Footing 45 min'").fetchall()
        assert [r["date"] for r in rows] == [day(2).isoformat()]
        # mais faite aujourd'hui, elle reste (« fait »), même si une autre du même nom suit
        calendrier.store(conn, calendrier.parse(garmin_feed(TODAY), TODAY), today=TODAY)
        add_activity(conn, "garmin:77", TODAY, "course", "Footing")
        calendrier.store(conn, calendrier.parse(recreated, TODAY), today=TODAY)
        rows = conn.execute("SELECT date FROM calendar_events WHERE title = 'Footing 45 min' ORDER BY date").fetchall()
        assert [r["date"] for r in rows] == [TODAY.isoformat(), day(2).isoformat()]


def test_planned_sessions_against_done_sessions():
    feed = "\r\n".join([
        "BEGIN:VCALENDAR", "PRODID:-//Garmin Connect//ICalProvider 1.0//EN",
        *[line for d, title in ((-3, "Fractionné 6 × 800 m"), (-2, "Footing 50 min"), (-1, "Renforcement"),
                                (0, "Seuil 3 × 3 km"), (2, "Sortie longue"))
          for line in ("BEGIN:VEVENT", f"DTSTART;VALUE=DATE:{day(d):%Y%m%d}", f"SUMMARY:{title}", "END:VEVENT")],
        "BEGIN:VEVENT", f"DTSTART;TZID=Europe/Paris:{day(-1):%Y%m%d}T100000", "SUMMARY:Trail des Crêtes",
        "LOCATION:Vercors", "END:VEVENT", "END:VCALENDAR"])
    with db.session() as conn:
        calendrier.store(conn, calendrier.parse(feed, day(-3)), today=day(-3))
        add_activity(conn, "garmin:1", day(-3))
        add_activity(conn, "garmin:2", day(-1), sport="trail", name="Trail des Crêtes")
        add_activity(conn, "garmin:3", day(-1), sport="velo")  # pas du renfo : la séance de renfo est manquée
        plan = calendrier.plan(conn, day(-7), day(7))
    state = {p["titre"]: (p["statut"], p["seance_id"]) for p in plan}
    assert state == {
        "Fractionné 6 × 800 m": ("fait", "garmin:1"), "Footing 50 min": ("manque", None),
        "Renforcement": ("manque", None), "Trail des Crêtes": ("fait", "garmin:2"),  # la course passe d'abord
        "Seuil 3 × 3 km": ("aujourdhui", None), "Sortie longue": ("a_venir", None)}
    assert calendrier.tally(plan) == {"prevues": 6, "faites": 2, "manquees": 2, "a_venir": 2, "courses": 1}


def plan_row(conn, uid: str, title: str, when: dt.date, sport: str = "course") -> None:
    conn.execute(calendrier.INSERT, (when.isoformat(), None, None, 1, title, None, None, "seance", sport, uid, db.now_iso()))


def garmin_calendar(conn, *sessions) -> None:
    """Le calendrier publié par Garmin Connect : (jour, titre)."""
    feed = "\r\n".join(["BEGIN:VCALENDAR", "PRODID:-//Garmin Connect//ICalProvider 1.0//EN",
                        *[line for n, (d, title) in enumerate(sessions) for line in (
                            "BEGIN:VEVENT", f"UID:20261227T041424Z-{900 + n}@172.23.128.1", f"DTSTART;VALUE=DATE:{d:%Y%m%d}",
                            f"SUMMARY:{title}", "END:VEVENT")], "END:VCALENDAR"])
    calendrier.store(conn, calendrier.parse(feed, TODAY), today=TODAY)
    db.set_meta(conn, "calendrier_info", json.dumps({"nom": "Garmin", "garmin": True}))


def test_a_planned_session_says_where_it_comes_from():
    """« ton plan » s'écrivait sous chaque séance du calendrier Garmin, sans le moindre plan dans Foulée."""
    with db.session() as conn:
        garmin_calendar(conn, (TODAY, "21KM-S8-8-Endurance"))
        plan_row(conn, "coach:4", "VMA courte (coach)", day(1))
        plan_row(conn, "plan:2:1:0", "Seuil 3 × 8 min (plan)", day(2))
        plan_row(conn, "parcours:7", "La boucle du soir", day(3))
        found = {p["titre"]: (p["origine"], p.get("sur_montre", False)) for p in calendrier.plan(conn, TODAY, day(5))}
        assert found == {"21KM-S8-8-Endurance": ("garmin", True), "VMA courte (coach)": ("coach", False),
                         "Seuil 3 × 8 min (plan)": ("plan", False), "La boucle du soir": ("parcours", False)}
        # un autre agenda (Google, celui du club) : rien ne part de là vers la montre
        db.set_meta(conn, "calendrier_info", json.dumps({"nom": "Club", "garmin": False}))
        assert [(p["origine"], "sur_montre" in p) for p in calendrier.plan(conn, TODAY, TODAY)] == [("agenda", False)]


def test_a_week_of_my_plan_sent_to_the_watch_shows_once():
    """Envoyée sur la montre, elle revient par le calendrier Garmin : chaque séance y était deux fois, et une fois
    courue, la seconde passait « manquée »."""
    with db.session() as conn:
        plan_row(conn, "plan:2:1:0", "Footing 45 min (plan)", TODAY)
        plan_row(conn, "plan:2:1:1", "Seuil 3 × 8 min (plan)", day(2))
        plan_row(conn, "plan:2:1:2", "Sortie longue 1 h 20 (plan)", day(4))
        calendrier.remember_sent(conn, "Sortie longue 1 h 20", "course", day(4).isoformat())  # partie, le calendrier pas encore relu
        garmin_calendar(conn, (TODAY, "Foulée Coach - Footing 45 min"), (day(2), "Foulée Coach - Seuil 3 × 8 min"),
                        (day(2), "Gainage"))
        add_activity(conn, "garmin:1", TODAY, name="Saint-Aubin - Foulée Coach - Footing 45 min")
        plan = calendrier.plan(conn, TODAY, day(5))
        assert [(p["titre"], p["origine"], p["statut"], p.get("sur_montre", False)) for p in plan] == [
            ("Footing 45 min (plan)", "plan", "fait", True), ("Seuil 3 × 8 min (plan)", "plan", "a_venir", True),
            ("Gainage", "garmin", "a_venir", True), ("Sortie longue 1 h 20 (plan)", "plan", "a_venir", True)]
        assert calendrier.tally(plan)["prevues"] == 4 and calendrier.tally(plan)["manquees"] == 0


# --------------------------------------------------------------- l'interface
def test_linking_the_calendar_adds_the_view_the_week_and_a_green_pill(calendar, caplog):
    caplog.set_level(logging.DEBUG)
    http = TestClient(web.create_app())
    assert http.get("/api/bootstrap").json()["calendrier"]["lie"] is False
    bad = http.put("/api/calendrier", json={"lien": calendar.link.replace(TOKEN, "0" * 32)}, headers=WRITE)
    assert bad.status_code == 400 and "annulée" in bad.json()["detail"] and vault.get_secret("calendrier") is None

    info = link(http, calendar)
    assert info["lie"] and info["masque"].endswith(TOKEN[-4:]) and info["lu"]["a_venir"] == 4
    assert info["vue"] == "calendrier" and vault.get_secret("calendrier") == calendar.link
    names = [v["id"] for v in http.get("/api/views").json()]
    assert names.index("calendrier") == names.index("accueil") + 1  # juste après l'Accueil, dans la colonne
    boot = http.get("/api/bootstrap").json()
    assert boot["calendrier"]["prochaine_course"]["titre"] == "10 km de la Vallée"
    pill = next(c for c in boot["connexions"] if c["cle"] == "calendrier")
    assert pill["etat"] == "ok" and pill["reglages"] == "calendrier"

    week = http.get("/api/semaine").json()
    planned = [p for d in week["jours"] for p in d["prevu"]]
    assert planned and {p["statut"] for p in planned} <= {"aujourdhui", "a_venir"}
    assert any(s["cle"] == "calendrier" for s in week["sources"])
    month = http.get("/api/calendrier", params={"start": TODAY.isoformat(),
                                                "end": day(20).isoformat()}).json()
    assert [e["titre"] for e in month["evenements"]][-1] == "10 km de la Vallée"
    assert month["bilan"]["courses"] == 1 and month["evenements"][-1]["heure"] == "09:30"

    # Le lien ne sort jamais : ni l'interface, ni les réglages exportés, ni le journal
    every = [http.get(path).text for path in ("/api/bootstrap", "/api/calendrier/statut", "/api/sync",
                                               "/api/reglages/export", "/api/views", "/api/semaine")]
    with db.session(readonly=True) as conn:
        every += [json.dumps([dict(r) for r in conn.execute("SELECT * FROM meta")]),
                  json.dumps([dict(r) for r in conn.execute("SELECT * FROM sync_log")])]
    assert secret_free(*every, caplog.text)

    gone = http.delete("/api/calendrier", headers=WRITE).json()
    assert gone["lie"] is False and vault.get_secret("calendrier") is None
    assert "calendrier" not in [v["id"] for v in http.get("/api/views").json()]
    assert not any(c["cle"] == "calendrier" for c in http.get("/api/bootstrap").json()["connexions"])
    assert http.get("/api/semaine").json()["plan"] is None


def test_a_cancelled_publication_turns_the_pill_red_and_pauses_it(calendar):
    http = TestClient(web.create_app())
    link(http, calendar)
    calendar.status = 404
    failed = http.post("/api/calendrier/actualiser", headers=WRITE)
    assert failed.status_code == 502 and "annulée" in failed.json()["detail"] and TOKEN not in failed.text
    pill = next(c for c in http.get("/api/sync").json()["connexions"] if c["cle"] == "calendrier")
    assert pill["etat"] == "ko" and pill["bloque"] and "colle le nouveau lien" in pill["texte"]
    with db.session(readonly=True) as conn:
        assert "calendrier" not in sync.due_sources(conn)  # en pause : réessayer ne sert à rien
        assert calendrier.plan(conn, TODAY, day(20))  # les séances déjà lues restent
    calendar.status = 200
    assert http.post("/api/calendrier/actualiser", headers=WRITE).status_code == 200
    pill = next(c for c in http.get("/api/sync").json()["connexions"] if c["cle"] == "calendrier")
    assert pill["etat"] == "ok" and not pill["bloque"]


def test_the_link_only_travels_through_the_machine_itself(calendar, monkeypatch):
    from foulee import access

    monkeypatch.setattr(access, "ITERATIONS", 1000)
    access.set_password("mot-de-passe-maison")
    lan = TestClient(web.create_app(), client=("192.168.0.50", 50000))
    host = {**WRITE, "Host": "192.168.0.19"}
    assert lan.post("/api/connexion", json={"mot_de_passe": "mot-de-passe-maison"}, headers=host).status_code == 200
    assert lan.put("/api/calendrier", json={"lien": calendar.link}, headers=host).status_code == 403
    assert vault.get_secret("calendrier") is None and calendar.hits == 0
    assert lan.get("/api/calendrier/statut", headers=host).json()["local"] is False


# ------------------------------------------------------------------ la synchro
def test_the_calendar_follows_the_sync_but_is_not_a_first_import(calendar):
    calendrier.save_url(calendar.link)
    assert sync.active_sources() == ["garmin", "calendrier"] and sync.can_sync()
    with db.session() as conn:
        assert sync.due_sources(conn) == ["calendrier"]  # avant le premier import : le calendrier seul
    result = sync.run(sources=["calendrier"])
    assert result["statut"] == "ok" and result["sources"]["calendrier"]["a_venir"] == 4
    with db.session(readonly=True) as conn:
        assert db.get_meta(conn, "last_sync") is None  # pas une synchro des données
        assert sync.due_sources(conn) == []  # lu à l'instant
        log = conn.execute("SELECT summary FROM sync_log").fetchone()["summary"]
    assert TOKEN not in log


def test_claude_sees_the_plan_but_never_the_link(calendar):
    from foulee import mcp_server

    http = TestClient(web.create_app())
    link(http, calendar)
    with db.session() as conn:
        add_activity(conn, "garmin:9", TODAY)
    state = mcp_server.statut()["calendrier"]
    assert state["lie"] and "masque" not in state
    plan = mcp_server.calendrier_entrainement()
    assert plan["evenements"][0]["statut"] == "fait" and plan["bilan"]["courses"] == 1
    week = mcp_server.semaine()
    assert any(p["titre"] == "Footing 45 min" for d in week["jours"] for p in d["prevu"])
    rows = mcp_server.requete_sql("SELECT * FROM meta")
    assert secret_free(state, plan, week, rows, mcp_server.schema_base())


def test_a_session_has_a_duration_only_when_it_is_written(isolated):
    """La même réponse partout (calendrier, séance du jour, Parcours, Claude) : calendrier.plan la donne."""
    with db.session() as conn:
        for title in ("Sortie longue 1 h 20", "21KM-S8-5-Endurance Fondamentale", "Seuil 3 × 10 min"):
            conn.execute(calendrier.INSERT, (TODAY.isoformat(), None, None, 1, title, None, None, "seance", "course", None, "x"))
        assert [p["minutes"] for p in calendrier.plan(conn, TODAY, TODAY)] == [80, None, None]


def test_claude_never_gets_a_guessed_session(isolated):
    """« Endurance fondamentale » : le dessin type (50 min) n'est pas le contenu prévu, Claude le citerait comme tel."""
    from foulee import mcp_server

    with db.session() as conn:
        for title in ("21KM-S8-5-Endurance Fondamentale", "Footing 45 min"):
            conn.execute(calendrier.INSERT, (TODAY.isoformat(), None, None, 1, title, None, None, "seance", "course", None, "x"))
        assert [p["esquisse_approchee"] for p in calendrier.plan(conn, TODAY, TODAY)] == [True, False]
    today = next(d["prevu"] for d in mcp_server.semaine()["jours"] if d["date"] == TODAY.isoformat())
    for guessed, written in (mcp_server.calendrier_entrainement()["evenements"], today):
        assert "blocs" not in guessed and guessed["contenu"] == "inconnu : le calendrier ne donne que le titre"
        assert written["blocs"][0]["duree_min"] == 45


def test_a_view_of_the_same_name_is_never_touched():
    with db.session() as conn:
        views.save_view(conn, "calendrier", "Calendrier", {"tuiles": []}, "calendar")
        mine = views.sync_calendar_view(conn, True)
        assert mine == "calendrier-2"
        views.sync_calendar_view(conn, False)
        assert [r["id"] for r in conn.execute("SELECT id FROM views WHERE id LIKE 'calendrier%'")] == ["calendrier"]


def test_deleting_a_profile_forgets_its_calendar(calendar):
    entry = utilisateurs.create("Léa")
    from foulee import config

    with config.using_profile(entry):
        calendrier.save_url(calendar.link)
        assert calendrier.linked()
    assert not calendrier.linked()  # chaque profil a le sien
    utilisateurs.delete(entry["id"])
    with config.using_profile(entry):
        assert not calendrier.linked()


def test_demo_has_a_calendar():
    from foulee import demo

    demo.build(days=40, second_profile=False)
    http = TestClient(web.create_app())
    boot = http.get("/api/bootstrap").json()
    assert boot["calendrier"]["lie"] and boot["calendrier"]["prochaine_course"]
    assert any(v["id"] == "calendrier" for v in boot["vues"])
    month = http.get("/api/calendrier", params={"start": day(-14).isoformat(), "end": day(30).isoformat()}).json()
    states = {e["statut"] for e in month["evenements"]}
    assert {"fait", "manque", "a_venir"} <= states
    assert http.put("/api/calendrier", json={"lien": "https://exemple.fr/a.ics"}, headers=WRITE).status_code == 400


# ------------------------------------------------------- relier à la main
def test_a_done_session_can_be_linked_by_hand_to_one_or_more_events():
    """L'automatique se trompe (la sortie de 45 min va au « Footing 50 min », pas au trail du jour) : elle se relie à
    la main au trail et à la course intermédiaire, le footing ne la reprend pas ; le vélo répond au renfo ; tout
    survit à une nouvelle lecture du calendrier, et « automatique » remet tout comme avant."""
    def garmin(stamp):   # Garmin refait l'UID de chaque événement à chaque publication (heure, identifiant, serveur)
        return "\r\n".join([
            "BEGIN:VCALENDAR", "PRODID:-//Garmin Connect//ICalProvider 1.0//EN",
            *[line for n, title in enumerate(("Renforcement", "Course intermédiaire", "Footing 50 min"))
              for line in ("BEGIN:VEVENT", f"DTSTART;VALUE=DATE:{day(-2):%Y%m%d}", f"UID:{stamp}Z-17783215{n}@172.23.128.{n}",
                           f"SUMMARY:{title}", "END:VEVENT")],
            "BEGIN:VEVENT", f"DTSTART;TZID=Europe/Paris:{day(-2):%Y%m%d}T100000", f"UID:{stamp}Z-30498480@172.23.128.1",
            "SUMMARY:Trail de Gandelu", "END:VEVENT", "END:VCALENDAR"])

    feed = garmin("20261207T041424")
    http = TestClient(web.create_app())
    with db.session() as conn:
        calendrier.store(conn, calendrier.parse(feed, day(-2)), today=day(-2))
        add_activity(conn, "garmin:7", day(-2), sport="trail", name="14,4 km")
        add_activity(conn, "garmin:8", day(-2), sport="velo", name="Home trainer")
        state = {p["titre"]: p["seance_id"] for p in calendrier.plan(conn, day(-7), day(7))}
        ids = {p["titre"]: p["id"] for p in calendrier.plan(conn, day(-7), day(7))}
    assert state["Footing 50 min"] == "garmin:7" and state["Trail de Gandelu"] is None and state["Renforcement"] is None

    choices = http.get("/api/calendrier/liens", params={"seance": "garmin:7"}).json()
    assert {e["titre"]: e["relie"] for e in choices["evenements"]}["Footing 50 min"] is True and not choices["manuel"]
    res = http.put("/api/calendrier/liens", params={"seance": "garmin:7"}, headers=WRITE,
                   json={"evenements": [ids["Trail de Gandelu"], ids["Course intermédiaire"]]})
    assert res.status_code == 200 and res.json()["manuel"]
    http.put("/api/calendrier/liens", params={"seance": "garmin:8"}, headers=WRITE, json={"evenements": [ids["Renforcement"]]})
    with db.session() as conn:
        calendrier.store(conn, calendrier.parse(garmin("20261208T050102"), day(-2)), today=day(-2))  # relu : id et UID changent
        plan = {p["titre"]: p for p in calendrier.plan(conn, day(-7), day(7))}
    assert {t: (p["seance_id"], p["lien"]) for t, p in plan.items()} == {
        "Renforcement": ("garmin:8", "manuel"), "Course intermédiaire": ("garmin:7", "manuel"),
        "Trail de Gandelu": ("garmin:7", "manuel"), "Footing 50 min": (None, None)}   # détaché : pas repris
    assert http.put("/api/calendrier/liens", params={"seance": "garmin:7"}, headers=WRITE,
                    json={"evenements": [999999]}).status_code == 400
    # retour à l'automatique
    assert http.delete("/api/calendrier/liens", params={"seance": "garmin:7"}, headers=WRITE).status_code == 200
    with db.session() as conn:
        plan = {p["titre"]: p for p in calendrier.plan(conn, day(-7), day(7))}
    assert plan["Footing 50 min"]["seance_id"] == "garmin:7" and plan["Footing 50 min"]["lien"] == "auto"
    assert plan["Renforcement"]["lien"] == "manuel"                      # l'autre séance garde son lien
    assert http.get("/api/calendrier/liens", params={"seance": "inconnue"}).status_code == 404


def test_the_coach_sees_what_the_student_linked_by_hand():
    """Chez le coach, le relais refait l'appariement : les liens faits à la main par l'élève passent d'abord."""
    from foulee.relais import club

    when = day(-2).isoformat()
    sessions = [{"cle": "garmin:7", "date": when, "sport": "course", "nom": "14,4 km", "duree_s": 2700},
                {"cle": "garmin:9", "date": when, "sport": "course", "nom": "Seuil", "duree_s": 2700}]
    items = [{"id": 1, "date": when, "titre": "Seuil", "sport": "course", "blocs": []},
             {"id": 2, "date": when, "titre": "Côtes", "sport": "course", "blocs": []}]
    plan = [{"date": when, "titre": "Trail de Gandelu", "type": "course", "sport": "trail", "seance": "garmin:7", "lien": "manuel"}]
    club._with_status(items, sessions, plan, None, [{"id": 2, "seance": "garmin:9", "lie": True}])
    assert items[1]["seance"]["cle"] == "garmin:9"            # reliée à la main
    assert items[0]["seance"] is None                          # garmin:9 est prise, garmin:7 sert le trail
    # l'extrait envoyé par l'élève garde ces liens (nettoyés), et seulement eux
    clean = club.clean_share({"plan": [{**plan[0], "seance": "garmin:7"}, {**plan[0], "seance": "x y", "lien": "manuel"}],
                              "liens_coach": [{"id": 2, "seance": "garmin:9", "lie": True}, {"id": "2", "seance": "garmin:9"},
                                              {"id": 3, "seance": "<script>", "lie": False}]})
    assert clean["plan"][0]["seance"] == "garmin:7" and "seance" not in clean["plan"][1]
    assert clean["liens_coach"] == [{"id": 2, "seance": "garmin:9", "lie": True}]
