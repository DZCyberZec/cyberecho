import importlib.machinery, importlib.util, os, tempfile, unittest

p = os.environ.get("WX_SCRIPT") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "cyberecho-wxscore")
spec = importlib.util.spec_from_loader("wx", importlib.machinery.SourceFileLoader("wx", p))
wx = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wx)

H = 1_794_423_600  # a full hour


def S(mae, csi, n=1000):
    return {"n": n, "mae": mae, "csi": csi}


class Scoring(unittest.TestCase):
    def test_wx_rain(self):
        self.assertTrue(all(map(wx.wx_rain, ["-RA", "TSRA BR", "+SHRA", "DZ"])))
        self.assertFalse(any(map(wx.wx_rain, ["", None, "BR", "FG", "RERA", "VCSH"])))

    def test_hourly_obs(self):
        o = wx.hourly_obs([(H - 600, 14, "BR"), (H + 1500, 15, ""), (H - 2400, 13, "-RA")])
        self.assertEqual(o[H][0], 14)  # nearest report to the hour (-10 min)
        self.assertTrue(o[H][1])  # -RA at H-40 min is inside the hour that ends at H
        self.assertEqual(o[H + 3600][1], False)  # the report at H+25 min belongs to the hour ending H+1h, no rain in it

    def test_score(self):
        obs = {H: (10.0, True), H + 3600: (12.0, False), H + 7200: (None, False)}
        fc = [("a", H, 0, 11.0, 0.0), ("a", H + 3600, 1, 11.0, 0.5), ("a", H + 7200, 2, 9.0, 0.0),
              ("a", H, 1, 9.0, 1.0)]  # hit at H (lead 1), false alarm at H+1h, lead 0 is not scored for rain
        s = wx.score(fc, obs)["a"]
        self.assertEqual(s["n"], 3)  # H+2h has no temperature observation
        self.assertAlmostEqual(s["mae"], (1 + 1 + 1) / 3)
        self.assertAlmostEqual(s["bias"], (1 - 1 - 1) / 3)
        self.assertEqual((s["mae0"], s["bias0"]), (1.0, 1.0))
        self.assertEqual((s["hit"], s["miss"], s["fa"]), (1, 0, 1))
        self.assertAlmostEqual(s["csi"], 0.5)
        dry = wx.score([("b", H, 1, 10.0, 0.0)], {H: (10.0, False)})["b"]
        self.assertEqual(dry["csi"], 1.0)  # nothing to forecast and nothing forecast


class Switch(unittest.TestCase):
    def test_rule(self):
        cur = S(1.5, 0.50)
        self.assertEqual(wx.decide({"best_match": cur, "x": S(1.2, 0.45)}, "best_match")[0], "x")  # exactly 0.3 and -0.05: ok
        self.assertIsNone(wx.decide({"best_match": cur, "x": S(1.25, 0.60)}, "best_match")[0])  # only 0.25 better
        self.assertIsNone(wx.decide({"best_match": cur, "x": S(1.0, 0.40)}, "best_match")[0])  # rain worse by 0.10
        self.assertIsNone(wx.decide({"best_match": cur, "x": S(0.5, 0.9, n=100)}, "best_match")[0])  # too few pairs
        self.assertIsNone(wx.decide({"x": S(0.5, 0.9)}, "best_match")[0])  # current unknown
        self.assertEqual(wx.decide({"best_match": cur, "x": S(1.1, 0.5), "y": S(0.9, 0.5)}, "best_match")[0], "y")  # best of the eligible
        self.assertEqual(wx.decide({"best_match": S(1.5, 0.5), "x": S(1.0, 0.5)}, "x")[0], None)  # current is already the best

    def test_set_model_and_current(self):
        with tempfile.TemporaryDirectory() as d:
            wx.MODEL_FILE = d + "/w/model"
            self.assertEqual(wx.current_model(), "best_match")
            wx.set_model("icon_eu")
            self.assertEqual(wx.current_model(), "icon_eu")
            os.remove(wx.MODEL_FILE)  # revert
            self.assertEqual(wx.current_model(), "best_match")


class Flow(unittest.TestCase):
    def test_report_and_switch(self):
        with tempfile.TemporaryDirectory() as d:
            wx.DB, wx.REPORT, wx.MODEL_FILE = d + "/db", d + "/report", d + "/w/model"
            wx.NOTIFY = d + "/notify"
            open(wx.NOTIFY, "w").write("#!/bin/sh\necho \"$1\" >> %s/sent\n" % d)
            os.chmod(wx.NOTIFY, 0o755)
            db = wx.connect()
            now = H + 9 * 86400
            for h in range(0, 9 * 24):  # hourly runs for 9 days; observed 10 C always, "good" model right, best_match 1 C warm
                t = H + h * 3600
                db.execute("INSERT INTO obs VALUES('LIPY',?,10,'')", (t,))
                for lead in range(0, 5):
                    for m, off in (("best_match", 1.0), ("icon_eu", 0.2)):
                        db.execute("INSERT INTO forecasts VALUES(?,?,?,?,?,0)", (t - lead * 3600, m, t, lead, 10 + off))
            db.commit()
            self.assertTrue(wx.report_due(db, now))
            txt = wx.run_report(db, now)
            self.assertEqual(wx.current_model(), "icon_eu")  # 0.8 C better, same rain
            self.assertIn("passo a icon_eu", txt)
            self.assertEqual(open(d + "/sent").read().count("\n"), 2)  # report + switch announcement
            self.assertEqual(db.execute("SELECT COUNT(*) FROM switches").fetchone()[0], 1)
            self.assertFalse(wx.report_due(db, now + 3600))  # weekly
            self.assertTrue(wx.report_due(db, now + 7 * 86400))
            self.assertIsNone(wx.decide(wx.station_scores(db, "LIPY", now), "icon_eu")[0])  # nothing beats it, no flip-flop


if __name__ == "__main__":
    unittest.main()
