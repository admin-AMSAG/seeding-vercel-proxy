import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import wifi_monitor as w

T0 = datetime(2026, 1, 5, 2, 0).timestamp()


def rows(states, step=5, link="wifi", up="1", t0=T0):
    return [dict(epoch=t0 + i * step, state=s, link=link, wifi_up=up, ssid="", bssid="",
                 signal="80", gateway_ms="", isp_ms="", internet_ms="", dns_ok="")
            for i, s in enumerate(states)]


class Tests(unittest.TestCase):
    def test_ping_parsing(self):
        self.assertEqual(w.parse_ping("Reply from 1.1.1.1: bytes=32 time=12ms TTL=57"), 12)
        self.assertEqual(w.parse_ping("Reply from 192.168.4.1: bytes=32 time<1ms TTL=64"), 1)
        self.assertEqual(w.parse_ping("64 bytes from 1.1.1.1: icmp_seq=0 ttl=57 time=9.871 ms"), 9.871)
        self.assertIsNone(w.parse_ping("Reply from 192.168.4.20: Destination host unreachable."))
        self.assertIsNone(w.parse_ping("Reply from 10.0.0.1: TTL expired in transit."))
        self.assertIsNone(w.parse_ping("Request timed out."))

    def test_netsh(self):
        on = ("    State                  : connected\n    SSID                   : My Home\n"
              "    AP BSSID               : AA:bb:cc:dd:ee:ff\n    Signal                 : 86% \n")
        self.assertEqual(w.parse_netsh(0, on), ("1", "My Home", "aa:bb:cc:dd:ee:ff", "86"))
        self.assertEqual(w.parse_netsh(0, "    State   : disconnected\n")[0], "0")
        self.assertEqual(w.parse_netsh(1, "needs location permission")[0], "")

    def test_classify(self):
        self.assertEqual(w.classify(2, True, 5, 9, True), "OK")
        self.assertEqual(w.classify(None, True, None, 9, None), "OK")
        self.assertEqual(w.classify(None, True, None, None, False), "HOME")
        self.assertEqual(w.classify(2, True, None, None, False), "ACCESS")
        self.assertEqual(w.classify(2, False, None, None, False), "ACCESS")
        self.assertEqual(w.classify(2, True, 5, None, False), "PROVIDER")
        self.assertEqual(w.classify(2, True, 5, 9, False), "DNS")

    def test_single_miss_is_not_an_outage(self):
        self.assertEqual(w.find_outages(rows(["OK", "HOME", "OK"])), ([], 1))

    def test_eero_restart_is_home(self):
        s = ["OK"] * 5 + ["ACCESS"] * 2 + ["HOME"] * 20 + ["ACCESS"] * 10 + ["OK"]
        out, _ = w.find_outages(rows(s, step=2))
        self.assertEqual([o["cause"] for o in out], ["HOME"])
        self.assertIn("restarts", " ".join(out[0]["notes"]))

    def test_late_wifi_blip_does_not_mask_nbn(self):
        s = ["OK"] + ["ACCESS"] * 60 + ["HOME"] * 3 + ["OK"]
        self.assertEqual(w.find_outages(rows(s, step=2))[0][0]["cause"], "ACCESS")

    def test_sleep_is_not_an_outage(self):
        r = rows(["OK"] * 3) + rows(["OK"] * 3, t0=T0 + 7200)
        self.assertEqual(w.find_outages(r), ([], 0))
        self.assertEqual(len(w.sessions(r)), 2)

    def test_recurring_across_midnight(self):
        r = []
        for d, m in ((0, 0), (1, 12), (2, -8)):
            r += rows(["OK", "ACCESS", "ACCESS", "OK"], t0=T0 - 7200 + d * 86400 + m * 60)
        self.assertEqual(w.recurring(w.find_outages(r)[0])[0], 3)

    def test_demo_report(self):
        with tempfile.TemporaryDirectory() as d:
            w.demo_logs(Path(d))
            title, out = w.write_report(Path(d), Path(d) / "r.html", demo=True)
            self.assertIn("nbn", title)
            self.assertEqual(len(out), 4)

    def test_live_loop_records_drop_and_survives_locked_log(self):
        start, real = time.time(), w.append_row
        calls = []

        def down():
            return 1.0 < time.time() - start < 3.0

        def flaky(*a):
            calls.append(1)
            if len(calls) == 3:
                raise PermissionError
            real(*a)
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.multiple(
                    w, INTERVAL=.2, FAST_INTERVAL=.2, append_row=flaky,
                    find_route=lambda: ("192.168.4.1", "wifi"),
                    find_isp_hop=lambda g: (None, False),
                    ping=lambda ip: None if down() and ip != "192.168.4.1" else 5.0,
                    tcp=lambda ip, port, refused_ok=False: None,
                    dns_ok=lambda s: not down(), wifi_info=lambda: ("1", "x", "", "80")):
            w.monitor(Path(d), Path(d) / "r.html", 5 / 3600)
            out, _ = w.find_outages(w.load(Path(d)))
        self.assertEqual([o["cause"] for o in out], ["ACCESS"])
        self.assertAlmostEqual(out[0]["end"] - out[0]["start"], 2, delta=.6)

    def test_empty(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIn("Nothing", w.write_report(Path(d), Path(d) / "r.html")[0])


if __name__ == "__main__":
    unittest.main()
