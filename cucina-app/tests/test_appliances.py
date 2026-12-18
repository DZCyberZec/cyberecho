import json
import sys
import tempfile
import unittest
from unittest import mock
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import appliances  # noqa: E402
import notifications  # noqa: E402
from appliances import TZ, MACHINES  # noqa: E402

REST = json.loads((Path(__file__).parent / "fixtures" / "appliances-rest.json").read_text())  # real states, 13 nov 12:30, both machines idle
T0 = int(datetime(2026, 11, 13, 14, 0, tzinfo=TZ).timestamp())  # a Friday at 14:00


def states(mid="washer", state="off", online="on", phase=None, rem=None, total=None, program=None, **extra):
    """The rest fixture with the entities of one machine overridden."""
    by = {s["entity_id"]: dict(s) for s in REST}
    e = MACHINES[mid]["e"]
    for key, val in dict(state=state, online=online, phase=phase, rem=rem, total=total, program=program, **extra).items():
        if val is not None:
            by[e[key].format(p=MACHINES[mid]["p"])]["state"] = str(val)
    return list(by.values())


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        appliances.DIR = Path(self.tmp.name)
        notifications.FILE, notifications.clock = Path(self.tmp.name) / "notifications.json", lambda: T0 + 600 * 60
        self.sent = []
        appliances.send_telegram = lambda text, quiet: self.sent.append((text, quiet))
        self.trs = {mid: {"id": mid} for mid in MACHINES}

    def tearDown(self):
        self.tmp.cleanup()

    def tick(self, t, mid="washer", ha_ok=True, **kw):
        return appliances.tick(self.trs, states(mid, **kw), T0 + t * 60, ha_ok)

    def washer(self, view):
        return view["appliances"][0]


class RealRestStates(Base):
    def test_idle_machines_at_rest(self):
        v = self.tick(0, state="off", online="off")  # the recorded values: state off, connectivity off, stale remaining 223
        self.assertEqual([a["state"] for a in v["appliances"]], ["idle", "idle"])
        self.assertEqual(v["events"], [])
        self.assertEqual(self.sent, [])
        self.assertFalse(v["appliances"][0]["online"])
        self.assertEqual([a["id"] for a in v["appliances"]], ["washer", "dryer"])

    def test_rest_values_read(self):
        r = appliances.read(MACHINES["washer"], {s["entity_id"]: s for s in REST})
        self.assertEqual((r["state"], r["online"], r["rem"], r["program"]), (None, False, 223, "cotone 40°"))  # offline: state not trusted
        r = appliances.read(MACHINES["dryer"], {s["entity_id"]: s for s in REST})
        self.assertEqual((r["rem"], r["program"], r["door"], r["problem"]), (218, "cotone", "closed", None))

    def test_all_unavailable_is_offline_not_a_cycle(self):
        dead = [{"entity_id": s["entity_id"], "state": "unavailable", "attributes": {}} for s in REST]
        v = appliances.tick(self.trs, dead, T0)
        self.assertEqual([a["state"] for a in v["appliances"]], ["offline", "offline"])
        v = appliances.tick(self.trs, [], T0 + 60, False)
        self.assertEqual([a["state"] for a in v["appliances"]], ["offline", "offline"])
        self.assertEqual(self.sent, [])


class Cycle(Base):
    def run_cycle(self, minutes=125, end_state="standby", **kw):
        for t in range(0, minutes + 1, 5):
            v = self.tick(t, state="running", online="on", phase="wash", rem=max(0, minutes - t), total=minutes, program=7, **kw)
        return v

    def test_normal_cycle_one_alert(self):
        v = self.run_cycle(125)
        w = self.washer(v)
        self.assertEqual((w["state"], w["program"]), ("running", "cotone 40°"))
        self.tick(126, state="running", phase="wash", rem=0, total=125, program=7)  # 0 left, but not for 90 s yet
        self.assertEqual(self.sent, [])
        v = self.tick(127, state="standby", online="on", phase="finished", rem=0, total=125)
        self.assertEqual(self.sent, [("Lavatrice finita (cotone 40°, 2 h 07)", False)])
        w = self.washer(v)
        self.assertEqual((w["state"], w["duration_min"]), ("done", 127))
        self.assertEqual(v["events"][0]["id"], "washer-%d" % T0)
        for t in (128, 129, 130, 200):  # off, offline, over and over: no repeat
            self.tick(t, state="off", online="off", phase="finished", rem=0, total=125)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.washer(self.tick(300, state="off", online="off"))["state"], "done")  # still "done" 3 h later
        self.assertEqual(self.washer(self.tick(60 * 15, state="off", online="off"))["state"], "idle")

    def test_finished_cycle_is_logged_for_the_notifications_page(self):
        self.run_cycle(125)
        self.tick(127, state="standby", online="on", phase="finished", rem=0, total=125)
        for t in (128, 129, 200):  # ticking on never doubles it
            self.tick(t, state="off", online="off", phase="finished", rem=0, total=125)
        out = notifications.listing()["notifications"]
        self.assertEqual([(n["id"], n["title"], n["detail"], n["source"], n["type"], n["read"]) for n in out],
                         [("washer-%d" % T0, "Lavatrice finita", "cotone 40°", "washer", "appliance_done", False)])
        self.assertTrue(out[0]["at"].startswith("2026-11-13T16:06:00"))

    def test_a_cycle_that_ended_hours_ago_is_logged_but_not_announced(self):
        self.tick(0, state="running", phase="wash", rem=4, total=60, program=7)
        v = self.tick(60 * 5, state="off", online="off")  # the server was down for 5 h
        self.assertEqual((v["events"], self.sent), ([], []))
        self.assertEqual(len(notifications.listing()["notifications"]), 1)

    def test_a_cancelled_cycle_leaves_nothing(self):
        self.tick(0, state="running", phase="wash", rem=60, total=120, program=7)
        self.tick(20, state="off", online="on", phase="wash", rem=40, total=120)
        self.assertEqual(notifications.listing()["notifications"], [])

    def test_a_new_problem_is_logged_once(self):
        self.tick(0, "dryer", state="off", online="off")
        self.assertEqual(notifications.listing()["notifications"], [])
        for t in (1, 2, 3):  # the tank stays full: one entry
            self.tick(t, "dryer", state="standby", online="on", tank="on")
        got = notifications.listing()["notifications"]
        self.assertEqual([(n["title"], n["type"], n["source"]) for n in got], [("Asciugatrice: serbatoio acqua pieno", "appliance_problem", "dryer")])
        self.tick(4, "dryer", state="standby", online="on", tank="off")  # emptied
        self.tick(5, "dryer", state="standby", online="on", tank="on")  # full again: a new one
        self.tick(6, "dryer", state="standby", online="on", tank="on", filter="on")  # plus the filter: only that one is new
        self.assertEqual([n["title"] for n in notifications.listing()["notifications"]],
                         ["Asciugatrice: filtro da pulire", "Asciugatrice: serbatoio acqua pieno", "Asciugatrice: serbatoio acqua pieno"])

    def test_offline_flapping_does_not_repeat_a_problem(self):
        self.tick(0, "dryer", state="standby", online="on", tank="on")
        self.tick(1, "dryer", state="off", online="off", tank="off")  # offline: the last reading stays
        self.tick(2, "dryer", state="standby", online="on", tank="on")
        self.assertEqual(len(notifications.listing()["notifications"]), 1)

    def test_pause_is_not_an_end(self):
        self.tick(0, state="running", phase="wash", rem=60, total=120, program=7)
        for t in (10, 20, 30, 40):
            v = self.tick(t, state="paused", phase="wash", rem=50, total=120)
            self.assertEqual((self.washer(v)["state"], self.washer(v)["remaining_min"], self.washer(v)["ends_at"]), ("paused", 60, None))
        self.assertEqual(self.sent, [])
        for t in (45, 50, 100, 110):  # unknown states and gaps in between: still the same cycle
            self.tick(t, state="unknown" if t < 100 else "running", phase="wash", rem=5 if t >= 100 else None, total=120)
        self.assertEqual(self.sent, [])
        self.tick(111, state="standby", phase="finished", rem=0, total=120)
        self.assertEqual(len(self.sent), 1)

    def test_stopped_early_or_short_is_silent(self):
        self.tick(0, state="running", phase="wash", rem=90, total=120, program=7)
        self.tick(30, state="running", phase="wash", rem=60, total=120)
        v = self.tick(31, state="off", phase="wash", rem=60, total=120)  # cancelled with an hour left
        self.assertEqual((self.sent, self.washer(v)["state"]), ([], "idle"))
        self.tick(100, state="running", phase="wash", rem=15, total=15, program=11)
        self.tick(102, state="standby", phase="finished", rem=0, total=15)  # 2 minutes: a test of the door, not a wash
        self.assertEqual(self.sent, [])

    def test_offline_when_over_is_the_normal_end(self):
        """Issue #651: the machine drops off the cloud when the cycle is over; the last reading says 2 minutes left."""
        self.tick(0, state="running", phase="spinning", rem=60, total=60, program=8)
        self.tick(58, state="running", phase="spinning", rem=2, total=60, program=8)
        self.tick(60, state="off", online="off", phase="spinning", rem=2, total=60, program=8)  # stale values, offline
        self.assertEqual(self.sent, [("Lavatrice finita (sintetici 40°, 1 h 00)", False)])

    def test_lost_mid_cycle_waits_then_estimates(self):
        self.tick(0, state="running", phase="wash", rem=100, total=120, program=7)
        self.tick(10, state="running", phase="wash", rem=90, total=120)
        for t in (20, 60, 99, 114):
            v = self.tick(t, state="unavailable", online="unavailable")
            self.assertEqual(self.washer(v)["state"], "running")
        self.assertEqual(self.sent, [])
        self.tick(116, state="unavailable", online="unavailable")  # expected end 100 min + 15 min grace
        self.assertEqual(self.sent, [("Lavatrice finita (cotone 40°, 2 h 01) ora stimata", False)])

    def test_back_after_outage_off_with_time_left_is_cancelled(self):
        self.tick(0, state="running", phase="wash", rem=100, total=120, program=7)
        self.tick(30, state="off", online="off")
        self.tick(31, state="off", online="on", rem=100)
        self.assertEqual(self.sent, [])

    def test_dryer_anti_crease_ends_the_cycle(self):
        for t, rem in ((0, 120), (60, 60), (118, 2)):
            self.tick(t, "dryer", state="running", phase="running", rem=rem, total=120)
        self.tick(121, "dryer", state="running", phase="anti_crease", rem=0, total=120)
        self.tick(180, "dryer", state="running", phase="anti_crease", rem=0, total=120)  # anti-crease goes on for a while: no second alert
        self.assertEqual(self.sent, [("Asciugatrice finita (cotone, 2 h 01)", False)])

    def test_zero_minutes_for_90_seconds(self):
        self.tick(0, "dryer", state="running", phase="running", rem=30, total=30, program="eco")
        self.tick(30, "dryer", state="running", phase="running", rem=0, total=30, program="eco")
        self.tick(31, "dryer", state="running", phase="running", rem=0, total=30, program="eco")
        self.assertEqual(self.sent, [])  # 60 s at zero
        self.tick(32, "dryer", state="running", phase="running", rem=0, total=30, program="eco")
        self.assertEqual(self.sent, [("Asciugatrice finita (eco, 32 min)", False)])
        self.tick(33, "dryer", state="running", phase="running", rem=0, total=30, program="eco")  # still "running": not a new cycle
        self.assertEqual(len(self.sent), 1)

    def test_dryer_tank_and_filter_told(self):
        self.tick(0, "dryer", state="running", phase="running", rem=40, total=40, program="towels")
        self.tick(38, "dryer", state="running", phase="running", rem=2, total=40, program="towels")
        v = self.tick(40, "dryer", state="standby", phase="finished", rem=0, total=40, program="towels", tank="on", filter="on")
        self.assertEqual(self.sent[0][0], "Asciugatrice finita (spugna, 40 min). Svuota il serbatoio dell'acqua. Pulisci il filtro")
        self.assertEqual(v["events"][0]["speech"], "L'asciugatrice ha finito. Svuota il serbatoio dell'acqua. Pulisci il filtro.")

    def test_telegram_failure_retries_then_sends_once(self):
        def boom(text, quiet):
            raise OSError("down")
        appliances.send_telegram = boom
        self.tick(0, state="running", phase="wash", rem=40, total=40, program=7)
        self.tick(38, state="running", phase="wash", rem=2, total=40)
        self.tick(41, state="standby", phase="finished", rem=0, total=40)
        self.assertFalse(self.trs["washer"]["done"]["sent"])
        appliances.send_telegram = lambda text, quiet: self.sent.append(text)
        self.tick(42, state="off")
        self.tick(43, state="off")
        self.assertEqual(len(self.sent), 1)
        self.tick(41 + 31, state="off")  # the alert is older than 30 min: not sent late
        self.assertEqual(len(self.sent), 1)

    def test_restart_mid_cycle_and_after_end(self):
        self.tick(0, state="running", phase="wash", rem=40, total=60, program=7)
        saved = json.loads((appliances.DIR / "state.json").read_text())
        self.trs = {mid: {**saved.get(mid, {}), "id": mid} for mid in MACHINES}  # as _load after a restart
        self.assertEqual(self.washer(self.tick(5, state="running", phase="wash", rem=35, total=60))["state"], "running")
        self.tick(58, state="running", phase="wash", rem=2, total=60)
        self.tick(61, state="standby", phase="finished", rem=0, total=60)
        self.assertEqual(len(self.sent), 1)
        saved = json.loads((appliances.DIR / "state.json").read_text())
        self.trs = {mid: {**saved.get(mid, {}), "id": mid} for mid in MACHINES}
        self.tick(62, state="off")
        self.assertEqual(len(self.sent), 1)  # a restart does not repeat it

    def test_first_seen_already_running_and_server_down_for_hours(self):
        self.tick(0, state="running", phase="wash", rem=30, total=60, program=7)  # first seen at 30 of 60 min
        self.assertEqual(self.trs["washer"]["active"]["start"], T0 - 30 * 60)
        self.tick(60 * 6, state="off", online="off", rem=30)  # server was away; stale values
        self.assertEqual(self.sent, [])  # left 30 > 5: cancelled, nothing late and wrong
        self.tick(60 * 7, state="running", phase="wash", rem=4, total=60, program=7)
        self.tick(60 * 11, state="off", online="off")
        self.assertEqual(self.sent, [])  # ended 4 hours ago: recorded, not announced
        self.assertEqual(self.trs["washer"]["done"]["quiet"], True)

    def test_night_sends_silently_and_never_speaks(self):
        n0 = T0 + 9 * 3600  # 23:00
        for t, st in ((0, "running"), (30, "running"), (31, "standby")):
            appliances.tick(self.trs, states(state=st, phase="wash" if t < 31 else "finished", rem=max(0, 30 - t), total=30, program=7), n0 + t * 60)
        self.assertEqual(self.sent, [("Lavatrice finita (cotone 40°, 31 min)", True)])
        with mock.patch.object(appliances.time, "time", return_value=n0 + 32 * 60):
            late = appliances.state_extras({"appliances": True})
        self.assertEqual([e["speak"] for e in late["appliance_events"]], [False])  # 23:00: the Echo stays quiet


class DelayedStart(Base):
    """Real values 13 nov 21:20: washer running + phase 11, remaining 630 (counts down to the END), program 170 min, sintetici 40."""
    DELAY = dict(state="running", online="on", phase="11", total=170, program=8)

    def test_scheduled_then_running_then_done_one_alert(self):
        v = self.tick(0, rem=630, **self.DELAY)
        w = self.washer(v)
        self.assertEqual((w["state"], w["program"], w["remaining_min"], w["duration_min"]), ("scheduled", "sintetici 40°", None, 170))
        self.assertEqual((w["starts_at"], w["ends_at"]), ("2026-11-13T21:40:00+01:00", "2026-11-14T00:30:00+01:00"))  # 14:00 + 630 min - 170 min
        n = notifications.listing()["notifications"]
        self.assertEqual([(x["title"], x["detail"], x["type"], x["source"]) for x in n],
                         [("Lavatrice programmata", "parte alle 21:40 · finisce verso le 00:30", "appliance_scheduled", "washer")])
        self.assertEqual((v["events"], self.sent), ([], []))  # no voice, no Telegram
        for t in range(1, 460, 30):  # the countdown does not reschedule or repeat the entry
            w = self.washer(self.tick(t, rem=630 - t, **self.DELAY))
        self.assertEqual((w["state"], w["starts_at"]), ("scheduled", "2026-11-13T21:40:00+01:00"))
        self.assertEqual(len(notifications.listing()["notifications"]), 1)
        w = self.washer(self.tick(580, state="running", phase="3", rem=170, total=170, program=8))  # starts: a normal cycle, no alert
        self.assertEqual((w["state"], w["starts_at"], w["remaining_min"]), ("running", None, 170))
        self.assertEqual(self.sent, [])
        self.tick(745, state="running", online="on", phase="spinning", rem=2, total=170, program=8)
        self.tick(750, state="standby", online="on", phase="finished", rem=0, total=170, program=8)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.washer(self.tick(751, state="off", online="off"))["state"], "done")

    def test_cancelled_delay_is_silent(self):
        self.tick(0, rem=630, **self.DELAY)
        w = self.washer(self.tick(10, state="off", online="on", phase="11", rem=620, total=170))
        self.assertEqual(w["state"], "idle")
        self.tick(20, state="standby", online="on", phase="0", rem=170, total=170)
        self.assertEqual((self.sent, self.washer(self.tick(30, state="off", online="off"))["state"]), ([], "idle"))
        self.assertEqual(len(notifications.listing()["notifications"]), 1)  # only «programmata»

    def test_offline_keeps_it_until_past_the_end(self):
        self.tick(0, rem=100, **self.DELAY)
        self.assertEqual(self.washer(self.tick(30, state="off", online="off"))["state"], "scheduled")
        self.assertEqual(self.washer(appliances.tick(self.trs, [], T0 + 40 * 60, False))["state"], "scheduled")  # HA down
        self.assertEqual(self.washer(self.tick(100 + 16, state="off", online="off"))["state"], "idle")
        self.assertEqual(self.sent, [])

    def test_changed_delay_is_a_new_entry_and_old_done_does_not_show(self):
        self.tick(0, state="running", phase="wash", rem=4, total=60, program=7)
        self.tick(5, state="standby", online="on", phase="finished", rem=0, total=60)
        self.assertEqual(self.washer(self.tick(6, state="off", online="off"))["state"], "done")
        self.tick(10, rem=300, **self.DELAY)
        self.assertEqual(self.washer(self.tick(11, rem=299, **self.DELAY))["state"], "scheduled")  # wins over «done»
        self.tick(12, rem=180, **self.DELAY)  # the user moved it
        self.assertEqual([n["detail"] for n in notifications.listing()["notifications"]][:2],
                         ["parte alle 14:22 · finisce verso le 17:12", "parte alle 16:20 · finisce verso le 19:10"])
        self.assertEqual(len(notifications.listing()["notifications"]), 3)  # done + 2 schedules
        self.assertEqual(len(self.sent), 1)  # the earlier «finita» only

    def test_dryer_and_no_remaining(self):
        v = self.tick(0, "dryer", state="standby", online="on", phase="delay_start_waiting", rem=120, total=218, program="cotton")
        d = v["appliances"][1]
        self.assertEqual((d["state"], d["starts_at"], d["ends_at"]), ("scheduled", "2026-11-13T14:00:00+01:00", "2026-11-13T16:00:00+01:00"))  # starts now
        v = self.tick(1, "washer", state="running", online="on", phase="11", rem=0, total=170)
        self.assertEqual(self.washer(v)["state"], "idle")  # no end time: nothing to promise

    def test_old_clients_ignore_it(self):
        v = self.tick(0, rem=630, **self.DELAY)
        self.assertEqual(self.washer(v)["state"], "scheduled")  # 3037 only shows running/paused/done: not shown, not broken


class StateExtras(Base):
    def test_speak_window_and_age(self):
        for hour, age_min, expect in ((9, 5, True), (9, 20, False), (7, 5, False), (21, 5, True), (22, 1, False)):
            at = int(datetime(2026, 11, 13, hour, 0, tzinfo=TZ).timestamp())
            appliances._view.update(at=at + age_min * 60, appliances=[], events=[
                {"id": "washer-1", "appliance": "washer", "kind": "done", "text": "t", "speech": "s", "at": appliances._iso(at)}])
            with mock.patch.object(appliances.time, "time", return_value=at + age_min * 60):
                got = appliances.state_extras({"appliances": True})
            self.assertEqual([e["speak"] for e in got["appliance_events"]], [expect], (hour, age_min))
        self.assertEqual(appliances.state_extras({}), {})  # profiles without the key have nothing

    def test_stale_view_says_offline(self):
        appliances._view.update(at=0, appliances=[], events=[])
        got = appliances.state_extras({"appliances": True})
        self.assertEqual([a["state"] for a in got["appliances"]], ["offline", "offline"])
        self.assertEqual(got["appliance_events"], [])
        self.assertEqual(set(got["appliances"][0]), {"id", "name", "state", "program", "remaining_min", "ends_at", "started_at", "starts_at", "done_at",
                                                      "duration_min", "online", "door", "problem", "updated_at"})


if __name__ == "__main__":
    unittest.main()
