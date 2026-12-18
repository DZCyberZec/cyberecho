"""Lavatrice e asciugatrice Hisense (HANDOFF §12at): end-of-cycle alerts and the state for the Echo and the voice bridge.

Read-only: only GETs of Home Assistant's ConnectLife entities, never a command to a machine. A thread polls HA every 30 s,
follows one cycle per machine (running -> done) and sends ONE Telegram message to the house group when it ends. States:
running (state "running"), paused/alarm (kept, the cycle goes on), unknown/offline (kept until the expected end).
A delayed start (phase delay_start_waiting, machine on) is state "scheduled" with starts_at/ends_at and one entry in the Notifiche log
(no Telegram, no voice); it becomes a normal cycle when the machine runs, or just vanishes when cancelled (never a "finita").
A cycle ends when the machine stops (standby/off) with <= 5 min left or its phase is finished, or while "running" with 0 min
left for 90 s (dryer anti-crease), or when it goes offline with <= 5 min left (it disconnects from the cloud after the end:
HA issue #651, option "Expose offline state" is on for both devices), or, offline mid-cycle, 15 min after the expected end
(message says "ora stimata"). Stopped early (> 5 min left) = cancelled, silent; < 5 min long = silent.
Files in APPLIANCES_DIR (rw, uid 10001): state.json (the trackers, so a restart neither loses nor repeats a cycle) and
status.json (the public view, read by the voice bridge). /api/v1/state gets "appliances" and "appliance_events" (contract in HANDOFF).
"""
import json
import os
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import notifications
import server

TZ = ZoneInfo("Europe/Rome")
DIR = Path(os.environ.get("APPLIANCES_DIR", "/app/appliances"))
POLL_S, TOL_MIN, MIN_CYCLE_MIN, GRACE_MIN, ZERO_S = 30, 5, 5, 15, 90
LATE_S, DONE_KEEP_S, EVENT_KEEP_S, SPEAK_S, PAUSE_MAX_S, STALE_S = 3 * 3600, 12 * 3600, 1800, 900, 6 * 3600, 300
SPEAK_FROM, SPEAK_TO = 8, 22  # the Echo speaks only between 8:00 and 21:59
FINISHED = ("finished", "anti_crease")  # dryer phases after the end; the washer's raw 10 is mapped to "finished"
WASHER_PHASE = {"0": "not_available", "1": "weigh", "2": "prewash", "3": "wash", "4": "rinsing", "7": "spinning", "8": "drying",
                "10": "finished", "11": "delay_start_waiting"}  # from the WF3S1214-MVT002-001 dictionary of the integration
WASHER_PROGRAM = {"5": "anti-allergico", "6": "pulizia cestello", "7": "cotone", "8": "sintetici", "9": "eco 40-60", "10": "lana",
                  "11": "rapido 15'", "14": "centrifuga", "16": "baby", "18": "sportivi", "19": "piumoni", "20": "risciacquo e centrifuga",
                  "24": "camicie", "41": "power 49'", "42": "auto"}
NO_TEMP = ("14", "20", "6")
DRYER_PROGRAM = {"auto": "auto", "allergy_care": "anti-allergico", "refresh": "rinfresca", "sportswear": "sportivi", "towels": "spugna",
                 "time": "a tempo", "cotton": "cotone", "baby_care": "baby", "synthetic": "sintetici", "wool": "lana", "delicates": "delicati",
                 "quick_30": "rapido 30'", "shirts": "camicie", "bedding": "biancheria letto", "down": "piumoni", "eco": "eco"}
MACHINES = {
    "washer": {"name": "Lavatrice", "say": "La lavatrice ha finito.", "p": "lavanderia_lavatrice", "program": WASHER_PROGRAM,
               "e": {"state": "sensor.{p}_stato_macchina", "phase": "sensor.{p}_fase_attuale_del_programma", "program": "sensor.{p}_seleziona_programma",
                     "temp": "select.{p}_temperatura", "rem": "sensor.{p}_tempo_rimanente_del_programma_selezionato",
                     "total": "sensor.{p}_tempo_totale_programma_selezionato", "door": "sensor.{p}_porta", "error": "sensor.{p}_codice_di_errore",
                     "online": "binary_sensor.{p}_connettivita"}},
    "dryer": {"name": "Asciugatrice", "say": "L'asciugatrice ha finito.", "p": "lavanderia_asciugatrice", "program": DRYER_PROGRAM,
              "e": {"state": "sensor.{p}_stato_macchina", "phase": "sensor.{p}_fase_attuale_del_programma", "program": "select.{p}_seleziona_programma",
                    "rem": "sensor.{p}_tempo_rimanente_del_programma_selezionato", "total": "sensor.{p}_tempo_totale_programma_selezionato",
                    "door": "binary_sensor.{p}_porta", "filter": "binary_sensor.{p}_pulire_il_filtro",
                    "tank": "binary_sensor.{p}_serbatoio_acqua_pieno", "online": "binary_sensor.{p}_connettivita"}},
}
_lock = threading.Lock()
_view = {"at": 0, "appliances": [], "events": []}


def _val(s):
    v = (s or {}).get("state")
    return None if v in (None, "", "unavailable", "unknown") else v


def _int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def read(m, by):
    """HA states -> what the logic needs. `state` is None when the machine is offline or HA has no value (stale values are not trusted)."""
    g = {k: by.get(eid.format(p=m["p"])) for k, eid in m["e"].items()}
    online = None if _val(g["online"]) is None else _val(g["online"]) == "on"
    phase = str(_val(g["phase"]) or "")
    phase = WASHER_PHASE.get(phase, phase)
    raw = str(_val(g["program"]) or "")
    prog = m["program"].get(raw, raw.replace("_", " ") or None)
    temp = _val(g.get("temp")) if raw not in NO_TEMP else None
    if prog and temp:
        prog += " a freddo" if temp == "cold" else f" {temp}°"
    problem = []
    if _val(g.get("error")) not in (None, "none"):
        problem.append("errore " + _val(g["error"]).replace("error_", "").replace("_", " ").upper())
    if _val(g.get("tank")) == "on":
        problem.append("serbatoio acqua pieno")
    if _val(g.get("filter")) == "on":
        problem.append("filtro da pulire")
    door = _val(g.get("door"))
    return {"gone": _val(g["state"]) is None, "online": online, "state": None if online is False else _val(g["state"]), "phase": phase,
            "rem": _int(_val(g["rem"])), "total": _int(_val(g["total"])), "program": prog,
            "door": {"open": "open", "closed": "closed", "on": "open", "off": "closed"}.get(door), "problem": "; ".join(problem) or None}


def fmt_dur(min_):
    h, m = divmod(int(min_), 60)
    return f"{h} h {m:02d}" if h else f"{m} min"


def message(m, done, problem):
    """("Lavatrice finita (cotone 40°, 2 h 05)", spoken sentence); problem is told too ("Svuota il serbatoio")."""
    inner = ", ".join(x for x in (done.get("program"), fmt_dur(done["dur_min"])) if x)
    extra = {"serbatoio acqua pieno": "Svuota il serbatoio dell'acqua", "filtro da pulire": "Pulisci il filtro"}
    todo = [extra.get(p, p.capitalize()) for p in (problem or "").split("; ") if p]
    return (f"{m['name']} finita ({inner})" + (" ora stimata" if done.get("est") else "") + "".join(f". {t}" for t in todo),
            m["say"] + "".join(f" {t}." for t in todo))


def step(tr, r, now):
    """Advance one machine's tracker with a reading; the finished cycle {at, dur_min, program, id, est, quiet} or None."""
    a = tr.get("active")
    s, rem = r["state"], r["rem"]
    if s == "running" and r["phase"] != "delay_start_waiting":
        if not a and (r["phase"] in FINISHED or rem == 0):
            return None  # still "running" after the end (dryer anti-crease): the cycle that just ended, not a new one
        if not a:
            a = tr["active"] = {"start": now - 60 * max(0, (r["total"] or 0) - (rem or 0)), "rem": rem, "seen": now, "program": None, "zero": None, "fin": False}
        a.update(seen=now, rem=rem if rem is not None else a["rem"], program=r["program"] or a["program"],
                 fin=a["fin"] or r["phase"] in FINISHED, zero=(a["zero"] or now) if rem == 0 else None)
        return _end(tr, now, now) if a["fin"] or (a["zero"] and now - a["zero"] >= ZERO_S) else None
    if not a:
        return None
    left = a["rem"] if a["rem"] is not None else 0
    expected = a["seen"] + left * 60 + 60  # when the cycle should be over, as last seen
    if s == "running":  # a delay-start phase
        return None
    if s in ("paused", "alarm"):
        if now - a["seen"] >= PAUSE_MAX_S:
            tr["active"] = None  # a forgotten pause is not an end
        return None
    if s in ("standby", "off"):
        if left <= TOL_MIN or a["fin"]:
            return _end(tr, now, min(now, expected))
        tr["active"] = None  # stopped with time left: cancelled
        return None
    # offline or no value: it disconnects from the cloud after the end; mid-cycle, wait for the expected end
    if left <= TOL_MIN:
        return _end(tr, now, min(now, expected))
    return _end(tr, now, expected, est=True) if now > a["seen"] + (left + GRACE_MIN) * 60 else None


def _end(tr, now, at, est=False):
    a, tr["active"] = tr["active"], None
    dur = max(0, int((at - a["start"]) // 60))
    if dur < MIN_CYCLE_MIN:
        return None
    return {"id": f"{tr['id']}-{int(a['start'])}", "at": int(at), "dur_min": dur, "program": a["program"], "est": est, "sent": False,
            "quiet": now - at > LATE_S}  # a cycle that ended hours ago (server was down) is recorded, not announced


def send_telegram(text, quiet):
    import telegram
    telegram.api("sendMessage", {"chat_id": telegram.chat(), "text": text, "disable_notification": quiet})


def notify_done(mid, m, done):
    """The finished cycle into the Notifiche log (notifications.py); late ones too: they are history, not announcements."""
    detail = ", ".join(x for x in (done.get("program"), "ora stimata" if done.get("est") else None) if x) or fmt_dur(done["dur_min"])
    notifications.add(done["id"], "appliance_done", mid, f"{m['name']} finita", detail, done["at"])


def notify_problems(m, tr, r, now):
    """A filter, tank or error that was not there at the last reading is a notification once; while the machine is offline the last reading stays."""
    if r["gone"] or r["online"] is False:
        return
    old = set((tr.get("problem") or "").split("; "))
    for i, p in enumerate((r["problem"] or "").split("; ")):
        if p and p not in old:
            notifications.add(f"{tr['id']}-problem-{now}-{i}", "appliance_problem", tr["id"], f"{m['name']}: {p}", None, now)
    tr["problem"] = r["problem"]


def clock(ts, now, pre="alle", day=True):
    """«alle 05:01», «domani alle 05:01» (the day only when it is not today and [day]; the end time never carries it: «finisce verso le 01:10»)."""
    days = (datetime.fromtimestamp(ts, TZ).date() - datetime.fromtimestamp(now, TZ).date()).days
    return ("domani " if day and days == 1 else "dopodomani " if day and days == 2 else "") + f"{pre} {datetime.fromtimestamp(ts, TZ):%H:%M}"


def schedule(mid, m, tr, r, now):
    """Follow a delayed start: the washer's remaining time counts down to the END (real values 13 nov: 630 min at 21:20 for a 12 h delay set
    at 19:50, program 170 min), so it starts at end - program. Kept while the machine is only offline; gone once it runs or is stopped."""
    sc = tr.get("sched")
    if r["phase"] == "delay_start_waiting" and r["state"] in ("running", "standby") and r["rem"]:
        tr["active"] = None  # a cycle cannot be in its delay: a stale one is dropped, silently
        ends = round((now + r["rem"] * 60) / 60) * 60
        if sc and abs(sc["ends"] - ends) <= 120:
            return  # same schedule: HA's whole minutes only make the estimate drift
        starts = max(now, ends - (r["total"] or 0) * 60)
        tr["sched"] = {"starts": starts, "ends": ends, "program": r["program"], "total": r["total"]}
        notifications.add(f"{mid}-sched-{ends}", "appliance_scheduled", mid, f"{m['name']} programmata",
                          f"parte {clock(starts, now)} · finisce {clock(ends, now, 'verso le', False)}", now)
    elif sc and (not r["gone"] and r["online"] is not False or now > sc["ends"] + GRACE_MIN * 60):
        tr["sched"] = None  # running (becomes a cycle), stopped (cancelled) or offline past its end


def _iso(t):
    return None if t is None else datetime.fromtimestamp(t, TZ).isoformat(timespec="seconds")


def public(mid, tr, r, now, ha_ok):
    a, d, sc, m = tr.get("active"), tr.get("done"), tr.get("sched"), MACHINES[mid]
    out = {"id": mid, "name": m["name"], "state": "idle", "program": None, "remaining_min": None, "ends_at": None, "started_at": None,
           "starts_at": None, "done_at": None, "duration_min": None, "online": r and r["online"], "door": r and r["door"], "problem": r and r["problem"],
           "updated_at": _iso(now)}
    if a:
        st = (r or {}).get("state")
        paused = st in ("paused", "alarm")
        if st == "running" and r["rem"] is not None:
            rem = r["rem"]
        else:  # paused: time stands still; offline: counting down from the last reading
            rem = a["rem"] or 0 if paused else max(0, (a["rem"] or 0) - int((now - a["seen"]) // 60))
        out.update(state="paused" if paused else "running", program=a["program"], remaining_min=rem, started_at=_iso(a["start"]),
                   ends_at=None if paused else _iso(now + rem * 60))
    elif sc:
        out.update(state="scheduled", program=sc["program"], starts_at=_iso(sc["starts"]), ends_at=_iso(sc["ends"]), duration_min=sc["total"])
    elif d and now - d["at"] < DONE_KEEP_S:
        out.update(state="done", program=d["program"], done_at=_iso(d["at"]), duration_min=d["dur_min"])
    elif not ha_ok or r is None or r["gone"]:
        out["state"] = "offline"
    return out


def events(trs, now):
    out = []
    for mid, tr in trs.items():
        d = tr.get("done")
        if d and not d["quiet"] and now - d["at"] <= EVENT_KEEP_S:
            out.append({"id": d["id"], "appliance": mid, "kind": "done", "text": d["text"], "speech": d["speech"], "at": _iso(d["at"]), "_at": d["at"]})
    return sorted(out, key=lambda e: e["_at"])


def _load():
    try:
        trs = json.loads((DIR / "state.json").read_text())
    except (OSError, ValueError):
        trs = {}
    return {mid: {**trs.get(mid, {}), "id": mid} for mid in MACHINES}


def _write(name, data):
    try:
        tmp = DIR / (name + ".tmp")
        tmp.write_text(json.dumps(data))
        os.chmod(tmp, 0o644)  # the bridge (another uid) reads status.json
        tmp.replace(DIR / name)
    except OSError as e:
        print("appliances save:", type(e).__name__, file=sys.stderr)


_seen = {}


def tick(trs, states, now, ha_ok=True):
    """One poll: advance every machine, announce what ended, refresh the public view."""
    by = {s["entity_id"]: s for s in states}
    apps = []
    for mid, m in MACHINES.items():
        tr, r = trs[mid], read(m, by) if ha_ok else None
        if r:
            key = (r["state"], r["phase"], r["online"])
            if _seen.get(mid) != key:
                _seen[mid] = key  # a line per change: the first real cycle shows the real values here
                print(f"appliance {mid}: state={r['state']} phase={r['phase']} online={r['online']} rem={r['rem']} total={r['total']}", file=sys.stderr)
            schedule(mid, m, tr, r, now)
            done = step(tr, r, now)
            if done:
                done["text"], done["speech"] = message(m, done, r["problem"])
                tr["done"] = done
                notify_done(mid, m, done)
            notify_problems(m, tr, r, now)
        apps.append(public(mid, tr, r, now, ha_ok))
        d = tr.get("done")
        if d and not d["sent"] and not d["quiet"] and now - d["at"] <= EVENT_KEEP_S:
            d["sent"] = True  # marked before the send: a crash never sends twice
            _write("state.json", trs)
            try:
                send_telegram(d["text"], not SPEAK_FROM <= datetime.fromtimestamp(now, TZ).hour < SPEAK_TO)
            except Exception as e:  # Telegram down: try again on the next poll while the alert is fresh
                d["sent"] = False
                print("appliances telegram:", type(e).__name__, e, file=sys.stderr)
    ev = events(trs, now)
    view = {"at": now, "appliances": apps, "events": [{k: v for k, v in e.items() if k != "_at"} for e in ev]}
    with _lock:
        _view.update(view)
    _write("state.json", trs)
    _write("status.json", view)
    return view


def run():
    trs = _load()
    while True:
        now = int(time.time())
        try:
            states, ok = server.ha("GET", "/api/states", timeout=10), True
        except Exception as e:
            print("appliances ha:", type(e).__name__, e, file=sys.stderr)
            states, ok = [], False
        try:
            tick(trs, states, now, ok)
        except Exception as e:  # never stop the poll
            print("appliances tick:", type(e).__name__, e, file=sys.stderr)
        time.sleep(POLL_S)


def start():
    if DIR.is_dir():
        threading.Thread(target=run, name="appliances", daemon=True).start()


def state_extras(profile):
    if not profile.get("appliances"):
        return {}
    now = time.time()
    with _lock:
        v = dict(_view)
    fresh = now - v["at"] < STALE_S
    apps = v["appliances"]
    if not fresh:  # thread not started yet or stuck: say so, do not show an empty kitchen
        apps = [{"id": mid, "name": m["name"], "state": "offline", "program": None, "remaining_min": None, "ends_at": None, "started_at": None,
                 "starts_at": None, "done_at": None, "duration_min": None, "online": None, "door": None, "problem": None, "updated_at": _iso(now)} for mid, m in MACHINES.items()]
    speak = SPEAK_FROM <= datetime.fromtimestamp(now, TZ).hour < SPEAK_TO
    evs = [{**e, "speak": speak and now - datetime.fromisoformat(e["at"]).timestamp() <= SPEAK_S} for e in v["events"]] if fresh else []
    return {"appliances": apps, "appliance_events": evs}
