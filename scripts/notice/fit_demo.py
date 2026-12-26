"""Une séance inventée, au format de la montre (un fichier FIT) : ses étapes et leurs allures visées, ses tours, une mesure par
seconde. Elle entre dans la démo par le même chemin qu'une vraie (demo_en_ligne.py)."""

import math
import random
from datetime import datetime, timedelta

from garmin_fit_sdk import Encoder, Profile

MESG = Profile["mesg_num"]


def speed(pace: str) -> float:
    """« 4:30 » au kilomètre, en m/s."""
    minutes, seconds = pace.split(":")
    return 1000 / (int(minutes) * 60 + int(seconds))


def step(kind: str, seconds: int, slow: str, fast: str, name: str = "") -> dict:
    """Une étape de la séance : sa durée, et la fourchette d'allure visée (« 4:44 », « 4:14 »)."""
    return {"intensity": kind, "duration_type": "time", "duration_value": seconds * 1000, "target_type": "speed", "target_value": 0,
            "custom_target_value_low": round(speed(slow) * 1000), "custom_target_value_high": round(speed(fast) * 1000),
            **({"notes": name} if name else {})}


def loop(first: int, times: int) -> dict:
    """Refaire les étapes depuis ``first``, ``times`` fois en tout."""
    return {"duration_type": "repeat_until_steps_cmplt", "duration_value": first, "target_type": "open", "target_value": times}


def workout_file(start: datetime, name: str, steps: list[dict], runs: list[tuple]) -> tuple[bytes, dict]:
    """(le fichier, {duree_s, distance_m, fc}). ``runs`` : (étape, secondes, allure courue, FC où l'on va) dans l'ordre. La montre
    coupe un tour à chaque étape, et à chaque kilomètre."""
    rng, enc = random.Random(3), Encoder()

    def write(kind: str, **fields) -> None:
        enc.write_mesg({"mesg_num": MESG[kind], **fields})

    write("FILE_ID", manufacturer="garmin", product=1, time_created=start, type="activity", serial_number=42)
    write("WORKOUT", sport="running", wkt_name=name, num_valid_steps=len(steps))
    for index, fields in enumerate(steps):
        write("WORKOUT_STEP", message_index=index, **fields)
    tick, run, now, heart, laps, beats = 0, 0.0, 2.6, 96.0, [], []
    for index, seconds, pace, wanted in runs:
        begun, from_, own = tick, run, []
        for left in range(seconds, 0, -1):
            now += (speed(pace) * (1 + 0.025 * math.sin(tick / 17) + rng.gauss(0, 0.01)) - now) * 0.3
            heart += (wanted - heart) / 32                                  # le cœur met une demi-minute à suivre
            tick, run = tick + 1, run + now
            own.append(heart + rng.gauss(0, 0.8))
            write("RECORD", timestamp=start + timedelta(seconds=tick), heart_rate=round(own[-1]), enhanced_speed=round(now, 3),
                  distance=round(run, 2), enhanced_altitude=140 + 3 * math.sin(tick / 300), cadence=86)
            if left == 1 or run - from_ >= 1000:
                laps.append((index, begun, tick, run - from_, own))
                beats += own
                begun, from_, own = tick, run, []
    for place, (index, begun, ended, meters, own) in enumerate(laps):
        write("LAP", message_index=place, start_time=start + timedelta(seconds=begun), timestamp=start + timedelta(seconds=ended),
              total_elapsed_time=float(ended - begun), total_timer_time=float(ended - begun), total_distance=round(meters, 2),
              avg_heart_rate=round(sum(own) / len(own)), max_heart_rate=round(max(own)), enhanced_avg_speed=round(meters / (ended - begun), 3),
              intensity=steps[index]["intensity"], wkt_step_index=index)
    write("SESSION", timestamp=start + timedelta(seconds=tick), start_time=start, sport="running", sub_sport="generic",
          total_elapsed_time=float(tick), total_timer_time=float(tick), total_distance=round(run, 1))
    return enc.close(), {"duree_s": tick, "distance_m": round(run), "fc": round(sum(beats) / len(beats))}
