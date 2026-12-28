"""Un faux COROS : l'inscription d'une appli, l'accord d'un membre, les jetons, et les outils dont Foulée se sert.

Les réponses reprennent les tournures relevées en décembre 2026 (documentation de COROS, applis publiques qui s'en servent, et un vrai
compte sans montre : son calendrier, et ce que COROS dit quand il n'a rien).
Une séance reçue passe par ``check_course``, qui applique les règles du schéma officiel : ce que le vrai refuserait échoue ici.
"""

import base64
import hashlib
import json
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import requests

TOOLS = ["querySportRecords", "queryActivitySummary", "queryActivityDetail", "queryActivityLapData", "downloadActivityFitFiles",
         "queryActivityFitFileDownloadUrls", "queryDailyHealthData", "querySleepOverview", "querySleepHrv", "queryEvoLab",
         "queryTrainingSchedule", "createScheduledWorkout", "updateScheduledWorkout", "queryScheduledWorkoutDetails",
         "uploadRouteFile", "queryDevices", "queryUserInfo"]


class Refused(Exception):
    """COROS refuse les paramètres d'un outil."""


def check_course(course):
    """Les règles du schéma de COROS pour une séance."""
    def need(ok, why):
        if not ok:
            raise Refused(why)

    need(set(course) == {"sportType", "courseName", "courseDescription", "sections"}, "champs de la séance")
    sport = course["sportType"]
    need(sport in (1, 2, 5), "sport")
    need(0 < len(course["courseName"]) <= 100 and course["courseDescription"].strip(), "nom et commentaire")
    need(isinstance(course["sections"], list) and course["sections"], "étapes")

    def plain(section, inside):
        need(not section.get("intervalGroup") and "sets" not in section and "repeats" not in section, "boucle dans une boucle")
        need(section.get("sectionType") in ((2, 3) if inside else (1, 2, 3, 4)), "genre d'étape")
        target, value = section.get("targetType"), section.get("targetValue")
        need(target in ({5: (1, 3, 4)}.get(sport, (1, 2, 4))), "mesure de l'étape")
        need(value is None if target == 4 else isinstance(value, int) and value > 0, "valeur de l'étape")
        effort = section.get("intensityType")
        low, high = section.get("intensityValueStart"), section.get("intensityValueEnd")
        if effort is None:
            need(low is None and high is None and "sectionIntensity" not in section, "intensité sans son genre")
            return
        need(effort in ((1, 4) if sport == 2 else (1, 2, 4)), "genre d'intensité")
        floor, top = {1: (30, 240), 2: (120, 1499), 4: (10, 2000)}[effort]
        need(isinstance(low, int) and isinstance(high, int) and floor <= low <= high <= top, "bornes de l'intensité")

    for section in course["sections"]:
        if section.get("intervalGroup"):
            need(set(section) == {"intervalGroup", "repeats", "sets"} and 1 <= section["repeats"] <= 20 and section["sets"], "boucle")
            for member in section["sets"]:
                plain(member, True)
        else:
            plain(section, False)


class FakeCoros:
    def __init__(self):
        self.clients = {}             # numéro d'appli → adresse de retour
        self.codes = {}               # code → (défi PKCE, appli)
        self.generation = 0           # les jetons : « acces-3 », « renouv-3 » ; seul le dernier vaut
        self.lifetime = 30 * 86400
        self.revoked = False
        self.calls = []               # (outil, arguments)
        self.activities = []          # voir ``activity``
        self.fits = {}                # numéro → contenu du fichier
        self.nights, self.hrv, self.days = {}, {}, {}
        self.fitness = "VO2max: 56\nRunning Level: 78\nThreshold Pace: 4:10 /km\nThreshold Heart Rate: 172 bpm\n5K: 19:50\nMarathon: 3:19:15"
        self.recovery = "Recovery: 88%\nLevel: Moderate training allowed\nEstimated Full Recovery: 9h"
        self.device = "Bound devices\n1. COROS PACE 3 (firmware 3.08)"
        self.schedule = {}            # numéro → {"date", "course"}
        self.next_id = 0              # le vrai compte 1, 2, 3… : le même numéro peut servir dans deux plans, à deux dates
        self.routes = []
        self.down = False             # ne répond pas
        self.silent = set()           # outils qui font leur travail, mais dont la réponse se perd
        self.renamed = set()          # outils que COROS a renommés
        self.trouble = {}             # outil → texte d'erreur rendu comme une réponse
        self.stream = False           # répond en flux (« data: … »)

    # ------------------------------------------------ ce que fait le membre
    def accept(self, url):
        """Il se connecte chez COROS et accepte : renvoie (état, code), comme la redirection."""
        parts, query = urlsplit(url), {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        assert parts.path == "/oauth2/authorize" and query["response_type"] == "code" and query["code_challenge_method"] == "S256"
        assert self.clients[query["client_id"]] == query["redirect_uri"] and "offline_access" in query["scope"]
        assert query["resource"] == "https://mcpeu.coros.com/mcp"
        code = f"code-{len(self.codes)}"
        self.codes[code] = (query["code_challenge"], query["client_id"])
        return query["state"], code

    def activity(self, start: datetime, *, sport=100, title="Outdoor Run", name=None, minutes=50, km=10.0, hr=148, fit=None):
        """Une séance dans son compte COROS (``start`` : l'heure universelle)."""
        ident = str(480644884506640000 + len(self.activities))
        self.activities.append({"id": ident, "start": start.replace(tzinfo=timezone.utc), "sport": sport, "title": title,
                                "name": name or title, "minutes": minutes, "km": km, "hr": hr})
        if fit is not None:
            self.fits[ident] = fit
        return ident

    # ---------------------------------------------------------- le serveur
    def __call__(self, method, url, *, headers, form=None, body=None):
        assert url.startswith("https://mcpeu.coros.com/"), url
        if self.down:
            raise requests.ConnectTimeout("injoignable")
        path = urlsplit(url).path
        if path == "/connect/register":
            assert body["token_endpoint_auth_method"] == "none" and body["client_name"] == "Foulée"
            assert set(body["grant_types"]) == {"authorization_code", "refresh_token"}
            client = f"appli-{len(self.clients) + 1}"
            self.clients[client] = body["redirect_uris"][0]
            return 201, json.dumps({"client_id": client, "client_id_issued_at": 1})
        if path == "/oauth2/token":
            return self._token(form)
        if path == "/oauth2/revoke":
            self.revoked = True
            return 200, ""
        assert path == "/mcp" and method == "POST" and "text/event-stream" in headers["Accept"]
        if headers.get("Authorization") != f"Bearer acces-{self.generation}" or self.revoked:
            return 401, ""
        reply = {"jsonrpc": "2.0", "id": body["id"], **self._rpc(body["method"], body["params"])}
        text = json.dumps(reply, ensure_ascii=False)
        return 200, f"event: message\ndata: {text}\n\n" if self.stream else text

    def _token(self, form):
        refused = 400, json.dumps({"error": "invalid_grant"})
        if form["client_id"] not in self.clients or self.revoked:
            return 401, json.dumps({"error": "invalid_client"})
        if form["grant_type"] == "authorization_code":
            challenge, client = self.codes.pop(form["code"], (None, None))
            said = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).decode().rstrip("=")
            if challenge != said or client != form["client_id"] or form["redirect_uri"] != self.clients[client]:
                return refused
        elif form["refresh_token"] != f"renouv-{self.generation}":   # un jeton de renouvellement ne sert qu'une fois
            return refused
        self.generation += 1
        return 200, json.dumps({"access_token": f"acces-{self.generation}", "refresh_token": f"renouv-{self.generation}",
                                "token_type": "Bearer", "expires_in": self.lifetime, "scope": "openid offline_access mcp.tools"})

    def _rpc(self, method, params):
        if method == "initialize":
            return {"result": {"protocolVersion": "2025-06-18", "serverInfo": {"name": "coros"}, "capabilities": {"tools": {}}}}
        if method == "tools/list":
            return {"result": {"tools": [{"name": n, "description": "…"} for n in TOOLS if n not in self.renamed]}}
        name, arguments = params["name"], params["arguments"]
        self.calls.append((name, arguments))
        if name not in TOOLS or name in self.renamed:
            return {"error": {"code": -32602, "message": "Unknown tool: invalid_tool_name"}}
        if name in self.trouble:
            return self._text(self.trouble[name])
        try:
            out = getattr(self, f"_{name}")(**arguments)
        except Refused as exc:
            return {"result": {"content": [{"type": "text", "text": f"Invalid arguments: {exc}"}], "isError": True}}
        if name in self.silent:
            raise requests.ReadTimeout("la réponse s'est perdue")
        return out if isinstance(out, dict) else self._text(out)

    @staticmethod
    def _text(text):
        # COROS écrit certains textes deux fois : une chaîne JSON dans la réponse
        return {"result": {"content": [{"type": "text", "text": json.dumps(text, ensure_ascii=False)}], "isError": False}}

    # ------------------------------------------------------------ les outils
    def _querySportRecords(self, startDate, endDate, sportTypeCodes, minDistanceKm, maxDistanceKm, minDurationMinutes,
                           maxDurationMinutes, maxAveragePace, locationKeyword, limit):
        assert sportTypeCodes == [65535]
        rows = [a for a in self.activities if startDate <= (a["start"] + timedelta(hours=1)).strftime("%Y%m%d") <= endDate]
        rows = sorted(rows, key=lambda a: a["start"], reverse=True)[:limit]
        if not rows:
            return "No sport records found for this period."
        lines = [f"Sport Records — {startDate} to {endDate} ({len(rows)} records)", "=" * 24, ""]
        for n, a in enumerate(rows, 1):
            stamp, seconds = int(a["start"].timestamp()), a["minutes"] * 60
            lines += [f"{n}. {a['title']} — {(a['start'] + timedelta(hours=1)).strftime('%Y-%m-%d')}", f"   Location: {a['name']}",
                      f"   Time Window: startTimestamp={stamp} | endTimestamp={stamp + seconds + 30}",
                      f"   Duration: {seconds // 3600}:{seconds % 3600 // 60:02d}:00 | Distance: {a['km']:.2f} km",
                      f"   Average Pace: 5:00 /km | Avg HR: {a['hr']} bpm | Calories: 1,020 kcal",
                      f"   LabelId: {a['id']} | SportType: {a['sport']}", ""]
        return "\n".join(lines)

    def _downloadActivityFitFiles(self, labelId, sportType):
        content = self.fits.get(labelId)
        if content is None:
            return "No FIT file found."
        return {"result": {"content": [
            {"type": "text", "text": "Returned raw FIT file(s)."},
            {"type": "resource", "resource": {"uri": f"coros://activity-fit-files/{labelId}.fit", "mimeType": "application/octet-stream",
                                              "blob": base64.b64encode(content).decode()}}]}}

    def _querySleepOverview(self, startDate, endDate):
        days = [d for d in sorted(self.nights) if startDate <= d.replace("-", "") <= endDate]
        last = f"{endDate[:4]}-{endDate[4:6]}-{endDate[6:]}\nSleep detail for this day is not available yet."
        return "\n".join(["Sleep Overview", "=" * 25, "Note: each record below is dated by its wake-up day.",
                          *([f"{d}\n{self.nights[d]}\n" for d in days] or [last])])

    def _querySleepHrv(self, startDate, endDate, days):
        assert days <= 7 and (datetime.strptime(endDate, "%Y%m%d") - datetime.strptime(startDate, "%Y%m%d")).days < 7
        found = [d for d in sorted(self.hrv) if startDate <= d.replace("-", "") <= endDate]
        head = [f"Sleep HRV — {startDate[:4]}-{startDate[4:6]}-{startDate[6:]} to {endDate[:4]}-{endDate[4:6]}-{endDate[6:]}", "=" * 25,
                "Note: dates are wake-up days (each value comes from the night that ended that morning)."]
        return "\n".join([*head, *([*[f"{d}:\n{self.hrv[d]}" for d in found], "Sleep HRV Time Series", "HRV: 12 ms"] if found else [
            f"No data found in the last {days} days.", f"No sleep HRV time series data found in the last {days} days."])])

    def _queryDailyHealthData(self, days):
        shown = [(date.today() - timedelta(days=back)).isoformat() for back in range(days - 1, -1, -1)]
        nothing = ("Steps: 0 | Calories: 0 kcal | Exercise: 0 min\nAverage Stress: No data\nRelaxed: No data\nLow: No data\nMedium: No data\n"
                   "High: No data\nHeart Rate: No data\nTest RHR: No data")
        return "\n".join([f"Daily Health Data — Last {days} days | HRV Baseline: 58 ms", "Note: sleep entries are dated by their wake-up day.",
                          *[f"--- {d.replace('-', '')} ---\n{self.days.get(d, nothing)}" for d in shown]])

    def _queryEvoLab(self, section):
        return {"overview": self.fitness, "recovery": self.recovery}[section]

    def _queryDevices(self):
        return self.device

    def _queryTrainingSchedule(self, startDate, endDate):
        lines = ["Training Schedule", "=" * 17]
        for ident, item in sorted(self.schedule.items(), key=lambda x: x[1]["date"]):
            if startDate <= item["date"] <= endDate:
                day = item["date"]
                lines += [f"{day[:4]}-{day[4:6]}-{day[6:]}", item["course"]["courseName"], "Standalone workout (scheduled from the workout library)",
                          f"idInPlan: {ident}", "Distance: 12.09 km", "Estimated Time: 1:06:00", "Load: 149 TL",
                          "To view or modify this workout, use queryScheduledWorkoutDetails then updateScheduledWorkout with this date and "
                          "idInPlan. To reschedule or remove it, use the COROS app.", ""]
        return "\n".join(lines)

    def _window(self, day):
        today = date.today()
        if not today.strftime("%Y%m%d") <= day <= (today + timedelta(days=90)).strftime("%Y%m%d"):
            raise Refused("date must be from today through today+90")

    def _createScheduledWorkout(self, date, course):
        self._window(date)
        check_course(course)
        self.next_id += 1
        self.schedule[str(self.next_id)] = {"date": date, "course": course}
        return f"Workout created and scheduled.\nidInPlan: {self.next_id}"

    def _updateScheduledWorkout(self, date, idInPlan, course):
        check_course(course)
        found = self.schedule.get(idInPlan)
        if found is None or found["date"] != date:
            raise Refused("scheduled workout not found on this date")
        found["course"] = course
        return f"Workout updated.\nidInPlan: {idInPlan}"

    def _queryScheduledWorkoutDetails(self, date, idInPlan):
        found = self.schedule[idInPlan]
        return f"Workout Detail\nEditable via MCP: yes\nCourse JSON: {json.dumps(found['course'], ensure_ascii=False)}\n"

    def _uploadRouteFile(self, fileName, fileContent, routeType, routeName):
        if routeName in [r["name"] for r in self.routes]:
            raise Refused("route already exists")
        assert fileName.endswith(".gpx") and fileContent.startswith("<?xml") and routeType == 2 and len(routeName) <= 95
        self.routes.append({"name": routeName, "gpx": fileContent})
        return f"Route file accepted: {routeName}, GPX, {fileContent.count('<trkpt')} points"


def night(score=82, asleep="7h 40min", awake="20 min", window="23:10 - 07:10"):
    return (f"Sleep Score: {score}\nDaily Sleep: {asleep} (incl. naps)\nMain Sleep (asleep): {asleep}\nDeep Sleep Ratio: 20%\n"
            f"Light Sleep Ratio: 56%\nREM Ratio: 20%\nAwake Ratio: 4%\nAwake Time: {awake}\nMain Sleep Window: {window}")
