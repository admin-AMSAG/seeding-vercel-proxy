#!/usr/bin/env python3
"""Overnight WiFi / internet drop-out monitor. Standard library only.

  python wifi_monitor.py            monitor until Ctrl+C, then open the report
  python wifi_monitor.py --report   rebuild and open the report from saved logs
  python wifi_monitor.py --demo     show an example report built from made-up data

Every few seconds it tests each link in the chain:
  this computer -> eero (gateway) -> internet provider -> internet, plus DNS.
The first broken link tells you where the fault is.
"""
import argparse
import csv
import ctypes
import html
import ipaddress
import os
import platform
import random
import re
import secrets
import shutil
import socket
import statistics
import struct
import subprocess
import sys
import tempfile
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
SYSTEM = platform.system()  # Windows / Darwin / Linux
INTERNET = ["1.1.1.1", "8.8.8.8"]
INTERVAL = 5          # seconds between checks when healthy
FAST_INTERVAL = 2     # ...and while something is wrong
GAP = 60              # longer silence than this = computer asleep / not running
FIELDS = ["epoch", "time", "state", "gateway_ms", "isp_ms", "internet_ms",
          "dns_ok", "link", "wifi_up", "ssid", "bssid", "signal"]
# States: OK, HOME (can't reach eero), ACCESS (eero fine, provider's first hop not
# answering), PROVIDER (provider's first hop fine, internet not), DNS (names only)
BAD = ("HOME", "ACCESS", "PROVIDER", "DNS")


# ---------------------------------------------------------------- probes
def run(cmd, timeout=5):
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           stdin=subprocess.DEVNULL, timeout=timeout,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return p.returncode, p.stdout.decode("utf-8", "replace")
    except (OSError, subprocess.TimeoutExpired):
        return -1, ""


def ping_cmd(ip, ttl=None):
    if SYSTEM == "Windows":
        return ["ping", "-n", "1", "-w", "1500"] + (["-i", str(ttl)] if ttl else []) + [ip]
    if SYSTEM == "Darwin":
        return ["ping", "-n", "-c", "1", "-W", "1500"] + (["-m", str(ttl)] if ttl else []) + [ip]
    return ["ping", "-n", "-c", "1", "-W", "2"] + (["-t", str(ttl)] if ttl else []) + [ip]


def parse_ping(out):
    """Round-trip ms, or None. Windows exits 0 even for 'host unreachable', and
    its words are translated, so look for the TTL that only a real reply has."""
    if not re.search(r"\bttl=\d+", out, re.I):
        return None
    m = re.search(r"[=<]\s*(\d+(?:[.,]\d+)?)\s*ms", out, re.I)
    return float(m.group(1).replace(",", ".")) if m else 1.0


def ping(ip):
    return parse_ping(run(ping_cmd(ip), 4)[1])


def tcp(ip, port, refused_ok=False):
    start = time.perf_counter()
    try:
        socket.create_connection((ip, port), timeout=2).close()
    except ConnectionRefusedError:
        if not refused_ok:
            return None
    except OSError:
        return None
    return (time.perf_counter() - start) * 1000


def dns_ok(server):
    """Ask for a random name, so a cached answer can't hide a failure."""
    qid = secrets.randbits(16)
    labels = [secrets.token_hex(6), "example", "com"]
    q = struct.pack(">6H", qid, 0x0100, 1, 0, 0, 0)
    q += b"".join(bytes([len(x)]) + x.encode() for x in labels) + b"\0\0\1\0\1"
    for _ in range(2):  # UDP: one lost packet isn't a DNS failure
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.settimeout(1.5)
                s.sendto(q, (server, 53))
                data = s.recv(1024)
            if len(data) >= 12:
                rid, flags = struct.unpack(">2H", data[:4])
                return rid == qid and (flags & 15) in (0, 3)  # answered / no such name
        except OSError:
            pass
    return False


def first(values):
    good = [v for v in values if v is not None]
    return min(good) if good else None


# ---------------------------------------------------------------- network facts
def find_route():
    """(gateway ip, link) where link is wifi / cable / other."""
    if SYSTEM == "Windows":
        script = ("$r=Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction Stop|"
                  "Sort-Object {$_.RouteMetric+$_.InterfaceMetric}|Select-Object -First 1;"
                  "$a=Get-NetAdapter -InterfaceIndex $r.ifIndex -ErrorAction SilentlyContinue;"
                  "\"$($r.NextHop)|$($a.PhysicalMediaType)\"")
        _, out = run(["powershell", "-NoProfile", "-Command", script], 20)
        m = re.search(r"(\d+\.\d+\.\d+\.\d+)\|(.*)", out)
        if not m or m.group(1) == "0.0.0.0":
            return None, "other"
        media = m.group(2)
        return m.group(1), ("wifi" if "802.11" in media else
                            "cable" if "802.3" in media else "other")
    if SYSTEM == "Darwin":
        _, out = run(["route", "-n", "get", "default"])
        gw = re.search(r"gateway: (\d+\.\d+\.\d+\.\d+)", out)
        dev = re.search(r"interface: (\S+)", out)
        if not gw or not dev:
            return None, "other"
        return gw.group(1), "wifi" if dev.group(1) == mac_wifi_device() else "cable"
    try:
        for line in Path("/proc/net/route").read_text().splitlines()[1:]:
            c = line.split()
            if c[1] == "00000000" and int(c[3], 16) & 2:
                gw = socket.inet_ntoa(struct.pack("<I", int(c[2], 16)))
                wifi = Path("/sys/class/net", c[0], "wireless").exists()
                return gw, "wifi" if wifi else "cable"
    except (OSError, IndexError, ValueError):
        pass
    return None, "other"


_mac_dev = None


def mac_wifi_device():
    global _mac_dev
    if _mac_dev is None:
        _, out = run(["networksetup", "-listallhardwareports"])
        m = re.search(r"Hardware Port: (?:Wi-Fi|AirPort)\s+Device: (\S+)", out)
        _mac_dev = m.group(1) if m else "en0"
    return _mac_dev


def parse_netsh(code, out):
    """wifi_up '1'/'0'/'' (unknown), ssid, bssid, signal %. Label text is translated
    on non-English Windows, but SSID/BSSID/% are not."""
    ssid = re.search(r"^\s*SSID\s*:\s*(.+?)\s*$", out, re.M)
    bssid = re.search(r"BSSID\s*:\s*([0-9a-f]{2}(?::[0-9a-f]{2}){5})", out, re.I)
    signal = re.search(r":\s*(\d+)\s*%", out)
    up = "1" if (ssid or bssid or signal) else ("0" if code == 0 and out.strip() else "")
    return (up, ssid.group(1) if ssid else "", bssid.group(1).lower() if bssid else "",
            signal.group(1) if signal else "")


def wifi_info():
    if SYSTEM == "Windows":
        return parse_netsh(*run(["netsh", "wlan", "show", "interfaces"]))
    if SYSTEM == "Darwin":  # macOS no longer gives network names to scripts
        _, out = run(["ifconfig", mac_wifi_device()])
        m = re.search(r"status: (\w+)", out)
        return ("" if not m else "1" if m.group(1) == "active" else "0"), "", "", ""
    if shutil.which("iw"):
        for dev in Path("/sys/class/net").glob("*/wireless"):
            _, out = run(["iw", "dev", dev.parent.name, "link"])
            ssid = re.search(r"SSID: (.+)", out)
            bssid = re.search(r"Connected to (\S+)", out)
            dbm = re.search(r"signal: (-\d+)", out)
            pct = str(max(0, min(100, 2 * (int(dbm.group(1)) + 100)))) if dbm else ""
            return ("1" if bssid else "0", ssid.group(1) if ssid else "",
                    bssid.group(1) if bssid else "", pct)
    return "", "", "", ""


def find_isp_hop(gateway):
    """First router beyond the eero that answers pings, plus whether a second home
    router (double NAT) seems to sit in between."""
    double = False
    for ttl in (2, 3, 4, 5):
        _, out = run(ping_cmd(INTERNET[0], ttl), 4)
        if parse_ping(out) is not None:
            break  # reached the destination
        hops = [ip for ip in re.findall(r"\d{1,3}(?:\.\d{1,3}){3}", out)
                if ip not in (INTERNET[0], gateway, "0.0.0.0")]
        for ip in hops:
            try:
                ipaddress.ip_address(ip)
            except ValueError:
                continue
            if ip.startswith("192.168."):
                double = True
            elif ping(ip) is not None:
                return ip, double
    return None, double


def classify(gateway_ms, isp_known, isp_ms, internet_ms, dns):
    if internet_ms is not None:
        return "DNS" if dns is False else "OK"
    if gateway_ms is None:
        return "HOME"
    return "PROVIDER" if isp_known and isp_ms is not None else "ACCESS"


# ---------------------------------------------------------------- monitoring
class KeepAwake:
    def __enter__(self):
        self.proc = None
        try:
            if SYSTEM == "Windows":
                ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)
            elif SYSTEM == "Darwin":
                self.proc = subprocess.Popen(["caffeinate", "-is", "-w", str(os.getpid())])
            elif shutil.which("systemd-inhibit"):
                self.proc = subprocess.Popen(
                    ["systemd-inhibit", "--what=sleep:idle", "--why=WiFi monitor",
                     "sleep", "infinity"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            print("Couldn't block sleep: please turn sleep off in settings.")
        return self

    def __exit__(self, *_):
        if SYSTEM == "Windows":
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
        if self.proc:
            self.proc.terminate()


def say(text):
    print(f"{datetime.now():%a %H:%M:%S}  {text}", flush=True)


def append_row(log_dir, row):
    path = log_dir / f"{datetime.fromtimestamp(float(row['epoch'])):%Y-%m-%d}.csv"
    new = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)


LIVE = {"OK": "All good",
        "HOME": "DROP: can't reach the eero",
        "ACCESS": "DROP: eero is fine, but nothing beyond it answers",
        "PROVIDER": "DROP: provider's first router is fine, but the internet isn't",
        "DNS": "DROP: internet is up, but website names aren't resolving"}


def monitor(log_dir, report, hours):
    log_dir.mkdir(parents=True, exist_ok=True)
    print("\nWiFi drop-out monitor. Leave this window open overnight.")
    print("Keep the computer plugged in, with the lid open. Press Ctrl+C to finish.\n")
    gateway, link = find_route()
    while not gateway:
        say("No router found. Is the computer connected (and any VPN off)? Retrying...")
        time.sleep(15)
        gateway, link = find_route()
    say(f"Router (eero): {gateway}   Connected by: {link}")
    if link == "other":
        say("NOTE: this looks like a VPN or unusual adapter. Turn any VPN off.")
    isp, double = find_isp_hop(gateway)
    say(f"Provider's first router: {isp or 'does not answer pings (that is common)'}")
    if double:
        say("NOTE: there seems to be a second router between the eero and the internet.")
    use_dns = dns_ok(gateway)

    end = time.time() + hours * 3600 if hours else None
    last_state, last_report, last_route = None, 0, time.time()
    last_isp = time.time()
    unsaved = []
    with KeepAwake(), ThreadPoolExecutor(16) as pool:
        while end is None or time.time() < end:
            t0 = time.time()
            gw = [pool.submit(ping, gateway), pool.submit(tcp, gateway, 53, True)]
            isp_job = pool.submit(ping, isp) if isp else None
            net = [pool.submit(ping, ip) for ip in INTERNET]
            net += [pool.submit(tcp, ip, 443) for ip in INTERNET]
            dns_job = pool.submit(dns_ok, gateway) if use_dns else None
            wifi_job = pool.submit(wifi_info) if link == "wifi" else None
            gw_ms = first(j.result() for j in gw)
            isp_ms = isp_job.result() if isp_job else None
            net_ms = first(j.result() for j in net)
            dns = dns_job.result() if dns_job else None
            wifi = wifi_job.result() if wifi_job else ("", "", "", "")
            if dns and gw_ms is None:
                gw_ms = 1.0  # it answered a DNS question, so it's reachable
            state = classify(gw_ms, bool(isp), isp_ms, net_ms, dns)

            def ms(v):
                return "" if v is None else f"{v:.1f}"
            unsaved.append(dict(zip(FIELDS, [
                f"{t0:.1f}", f"{datetime.fromtimestamp(t0):%Y-%m-%d %H:%M:%S}", state,
                ms(gw_ms), ms(isp_ms), ms(net_ms), "" if dns is None else int(dns),
                link, *wifi])))
            try:
                while unsaved:
                    append_row(log_dir, unsaved[0])
                    unsaved.pop(0)
            except OSError:  # e.g. the log is open in Excel: keep going, retry next time
                if len(unsaved) == 1:
                    say("Can't write the log file. If it's open in another program, close it.")
            if state != last_state:
                say(LIVE[state])
                last_state = state
            now = time.time()
            if now - last_report > 60:
                try:
                    write_report(log_dir, report)
                except OSError:
                    pass
                last_report = now
            if state == "HOME" and now - last_route > 30:
                last_route = now  # may have hopped to another network
                new_gw, new_link = find_route()
                if new_gw and new_gw != gateway:
                    say(f"NOTE: computer moved to a different router, {new_gw}")
                    gateway, link = new_gw, new_link
                    isp, use_dns = None, dns_ok(gateway)
            elif state == "OK" and not isp and now - last_isp > 900:
                last_isp = now
                isp, _ = find_isp_hop(gateway)
            pause = INTERVAL if state == "OK" else FAST_INTERVAL
            time.sleep(max(0.2, pause - (time.time() - t0)))


# ---------------------------------------------------------------- analysis
def load(log_dir):
    rows = []
    for path in sorted(log_dir.glob("*.csv"))[-15:]:  # about two weeks
        with path.open(newline="", encoding="utf-8", errors="replace") as f:
            for r in csv.DictReader(line.replace("\0", "") for line in f):
                try:
                    r["epoch"] = float(r["epoch"])
                except (TypeError, ValueError):
                    continue
                if r.get("state") == "OK" or r.get("state") in BAD:
                    rows.append(r)
    rows.sort(key=lambda r: r["epoch"])
    return rows


def sessions(rows):
    """Unbroken stretches of monitoring."""
    out = []
    for r in rows:
        if out and r["epoch"] - out[-1][-1]["epoch"] <= GAP:
            out[-1].append(r)
        else:
            out.append([r])
    return out


def judge(bad):
    """Cause of one outage = the first fault seen twice in a row. A restarting eero
    can look like an internet fault for a few seconds before its WiFi vanishes, so
    a HOME fault early on takes priority."""
    start = bad[0]["epoch"]
    confirmed = [b for a, b in zip(bad, bad[1:]) if a["state"] == b["state"]]
    for r in confirmed:
        if r["state"] == "HOME" and r["epoch"] - start <= 20:
            return "HOME"
    return confirmed[0]["state"] if confirmed else bad[0]["state"]


def find_outages(rows):
    outages, blips = [], 0
    for sess in sessions(rows):
        i = 0
        while i < len(sess):
            if sess[i]["state"] == "OK":
                i += 1
                continue
            j = i
            while j < len(sess) and sess[j]["state"] != "OK":
                j += 1
            bad = sess[i:j]
            need = 3 if all(r["state"] == "DNS" for r in bad) else 2
            if len(bad) < need:
                blips += 1
            else:
                ended = j < len(sess)
                stop = (sess[j] if ended else bad[-1])["epoch"]
                before = [r for r in sess[max(0, i - 15):i] if r["state"] == "OK"]
                outages.append(describe(bad, stop, ended, before, sess[j] if ended else None))
            i = j
    return outages, blips


def describe(bad, stop, ended, before, after):
    cause = judge(bad)
    notes = []
    states = {r["state"] for r in bad}
    wired = bad[0]["link"] == "cable"
    if cause == "HOME":
        down = any(r["wifi_up"] == "0" for r in bad)
        if wired:
            notes.append("Lost the eero even over a cable, so this isn't a wireless problem")
        elif down:
            notes.append("The computer was disconnected from WiFi")
        elif any(r["wifi_up"] == "1" for r in bad):
            notes.append("WiFi stayed connected but the eero stopped answering")
        if states & {"ACCESS", "PROVIDER"} and stop - bad[0]["epoch"] >= 45:
            notes.append("The eero came back before the internet did, as when an eero restarts")
        sig = [int(r["signal"]) for r in before if (r["signal"] or "").isdigit()]
        if sig:
            s = round(statistics.median(sig))
            notes.append(f"Signal just before: {s}%" + (" (weak)" if s < 45 else ""))
        if after and before and after["bssid"] and before[-1]["bssid"] \
                and after["bssid"] != before[-1]["bssid"]:
            notes.append("Reconnected to a different eero unit or band")
    elif cause == "ACCESS":
        notes.append("The eero kept answering; nothing past it did")
    elif cause == "PROVIDER":
        notes.append("The provider's first router kept answering, so nbn and eero links were up")
    else:
        notes.append("Connection was up, but website names couldn't be looked up")
    if not ended:
        notes.append("Monitoring stopped before this ended")
    return {"start": bad[0]["epoch"], "end": stop, "cause": cause,
            "group": "NET" if cause in ("ACCESS", "PROVIDER") else cause,
            "wired": wired, "notes": notes}


def night_of(epoch):
    return (datetime.fromtimestamp(epoch) - timedelta(hours=12)).date()


def recurring(outages):
    """Clock times (minutes after noon) hit on 2+ nights within half an hour."""
    pts = sorted((((datetime.fromtimestamp(o["start"]) - timedelta(hours=12)).hour * 60
                   + datetime.fromtimestamp(o["start"]).minute), night_of(o["start"]))
                 for o in outages)
    best = None
    for i, (m, _) in enumerate(pts):
        win = [p for p in pts[i:] if p[0] - m <= 30]
        nights = len({n for _, n in win})
        if nights >= 2 and (best is None or nights > best[0]):
            best = (nights, win[0][0], win[-1][0])
    return best


def verdict(outages):
    if not outages:
        return ("No drop-outs recorded",
                ["Nothing failed while the monitor was running. If you noticed a problem anyway, "
                 "check the timeline covers that time, and that it affected this computer."])
    n = len(outages)
    count = {g: sum(o["group"] == g for o in outages) for g in ("HOME", "NET", "DNS")}
    top = max(count, key=count.get)
    if count[top] <= n / 2:
        return ("Mixed causes: no single culprit",
                [f"{count['HOME']} between the computer and the eero, {count['NET']} beyond the "
                 f"eero, {count['DNS']} name lookup (DNS). Look at each one below."])
    share = f"{count[top]} of {n} drop-out{'s' if n > 1 else ''}"
    mine = [o for o in outages if o["group"] == top]
    if top == "HOME":
        if all(o["wired"] for o in mine):
            return ("Most likely the eero itself, not the nbn",
                    [f"In {share}, this computer lost the eero over a network cable.",
                     "Next: check the eero's power supply and the cable, and whether the eero app "
                     "shows a restart or update at that time. Then contact eero support."])
        return ("Most likely your WiFi (the eero or this computer), not the nbn",
                [f"In {share}, this computer couldn't even reach the eero, which happens before "
                 "the nbn is involved.",
                 "To tell the eero from this computer: did other devices drop at the same time? "
                 "Or run the monitor with a cable plugged into the eero. If the cable stays up, "
                 "it's wireless; if it drops too, the eero is restarting or failing."])
    if top == "NET":
        if sum(o["cause"] == "PROVIDER" for o in mine) > len(mine) / 2:
            return ("Most likely your internet provider's network, not the eero",
                    [f"In {share}, the eero was fine and so was your provider's first router, but "
                     "the internet beyond it wasn't reachable.",
                     "Next: send your provider the times below."])
        return ("Most likely the nbn or your provider, not your WiFi",
                [f"In {share}, the eero kept answering but nothing beyond it did.",
                 "One thing this can't rule out from inside your home: the eero's internet port, "
                 "or the cable between the eero and the nbn box. During a drop, look at the nbn "
                 "box. A red or unlit optical light points to the nbn fibre. If its lights are "
                 "normal, swap that cable first.",
                 "Next: send your provider the times below and ask them to check for line drops "
                 "and session resets at those times."])
    return ("Most likely DNS (website name lookup), not the WiFi or nbn line",
            [f"In {share}, the connection was up but names couldn't be looked up through the eero.",
             "Next: in the eero app's network settings, try custom DNS (1.1.1.1 and 8.8.8.8), and "
             "try turning off eero's ad blocking or advanced security if you use them."])


# ---------------------------------------------------------------- report
NAMES = {"HOME": "Computer to eero", "NET": "Beyond the eero (nbn / provider)", "DNS": "DNS"}
CSS = """
:root{color-scheme:light dark;--bg:#fff;--ink:#191919;--ink2:#666;--line:#ddd;--track:#e6e6e6;
--HOME:#257de0;--NET:#f47230;--DNS:#00b894}
@media(prefers-color-scheme:dark){:root{--bg:#191919;--ink:#efefef;--ink2:#9c9c9c;--line:#383838;
--track:#383838;--HOME:#338ced;--NET:#e76624;--DNS:#00a888}}
body{background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,sans-serif;max-width:900px;
margin:0 auto;padding:32px 16px}h1{font-size:28px;line-height:1.25;margin:0 0 12px}
h2{font-size:18px;margin:36px 0 8px}p{margin:0 0 10px;max-width:68ch}.dim{color:var(--ink2)}
.demo{border:2px solid var(--ink);padding:8px 12px;font-weight:600;margin-bottom:24px}
.key{display:flex;flex-wrap:wrap;gap:6px 20px;font-size:14px;margin-bottom:12px}
.key i{display:inline-block;width:12px;height:12px;border-radius:3px;margin-right:6px}
.row{display:grid;grid-template-columns:92px 1fr;gap:10px;align-items:center;margin:8px 0;font-size:14px}
.bar{position:relative;height:26px}.on{position:absolute;top:9px;height:8px;background:var(--track);
border-radius:4px}.hit{position:absolute;top:0;height:26px;min-width:6px;border-radius:3px;
box-shadow:0 0 0 2px var(--bg)}.hit:focus-visible{outline:2px solid var(--ink)}
.hit::before{content:"";position:absolute;inset:0 -8px}
.hit:hover::after,.hit:focus::after{content:attr(data-tip);position:absolute;bottom:32px;
background:var(--ink);color:var(--bg);padding:5px 9px;border-radius:5px;width:max-content;max-width:180px;
font-size:13px;line-height:1.35;z-index:9}
.hit.l::after{left:0}.hit.r::after{right:0}
.axis{position:relative;height:20px;color:var(--ink2);font-size:12px}
.axis span{position:absolute;transform:translateX(-50%);white-space:nowrap}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:14px}
th,td{text-align:left;padding:8px 14px 8px 0;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--ink2);font-weight:500}td:nth-child(-n+2){white-space:nowrap}
"""


def length(sec):
    sec = max(1, round(sec))
    if sec < 60:
        return f"{sec} sec"
    if sec < 3600:
        return f"{sec // 60} min {sec % 60:02d} sec"
    return f"{sec // 3600} hr {sec % 3600 // 60:02d} min"


def clock(dt):
    return dt.strftime("%I:%M %p").lstrip("0").lower()


def since_noon(epoch, night):
    base = datetime.combine(night, datetime.min.time()) + timedelta(hours=12)
    return (datetime.fromtimestamp(epoch) - base).total_seconds() / 3600


def timeline(rows, outages):
    spans = []  # (night, from, to) in hours after noon
    for sess in sessions(rows):
        a = sess[0]["epoch"]
        while a <= sess[-1]["epoch"]:
            night = night_of(a)
            stop = min(sess[-1]["epoch"],
                       (datetime.combine(night, datetime.min.time())
                        + timedelta(hours=36)).timestamp())
            spans.append((night, since_noon(a, night), since_noon(stop, night)))
            a = stop + 1
    nights = sorted({s[0] for s in spans})[-14:]
    spans = [s for s in spans if s[0] in nights]
    lo = int(min(s[1] for s in spans))
    hi = max(lo + 1, min(24, int(max(s[2] for s in spans)) + 1))

    def pct(h):
        return max(0, min(100, (h - lo) / (hi - lo) * 100))
    out = []
    for n in nights:
        bars = "".join(f'<div class="on" style="left:{pct(a):.3f}%;width:{pct(b) - pct(a):.3f}%">'
                       "</div>" for m, a, b in spans if m == n)
        for o in outages:
            if night_of(o["start"]) != n:
                continue
            a = pct(since_noon(o["start"], n))
            b = pct(since_noon(o["end"], n))
            tip = (f"{clock(datetime.fromtimestamp(o['start']))}, "
                   f"{length(o['end'] - o['start'])}: {NAMES[o['group']]}")
            bars += (f'<div class="hit {"l" if a < 50 else "r"}" tabindex="0" role="img" '
                     f'aria-label="{html.escape(tip)}" data-tip="{html.escape(tip)}" '
                     f'style="left:min({a:.3f}%,calc(100% - 6px));width:{b - a:.3f}%;'
                     f'background:var(--{o["group"]})"></div>')
        out.append(f'<div class="row"><div>{n:%a} {n.day} {n:%b}</div><div class="bar">{bars}</div></div>')
    step = max(1, -(-(hi - lo) // 8))
    ticks = "".join(f'<span style="left:{pct(h):.2f}%">{(h + 11) % 12 + 1}'
                    f'{"pm" if h % 24 < 12 else "am"}</span>' for h in range(lo, hi + 1, step))
    out.append(f'<div class="row"><div></div><div class="axis">{ticks}</div></div>')
    return "".join(out)


def write_report(log_dir, path, demo=False):
    rows = load(log_dir)
    outages, blips = find_outages(rows)
    title, paras = verdict(outages) if rows else ("Nothing recorded yet", ["Run the monitor first."])
    watched = sum(s[-1]["epoch"] - s[0]["epoch"] for s in sessions(rows))
    if rows and not outages and watched < 6 * 3600:
        title = "No drop-outs yet"
    rep = recurring(outages)
    if rep:
        base = datetime(2000, 1, 1, 12)
        a, b = (clock(base + timedelta(minutes=m)) for m in rep[1:])
        paras.insert(1, f"There is a pattern: drop-outs started {'at ' + a if a == b else f'between {a} and {b}'} "
                        f"on {rep[0]} nights. A regular time suggests something scheduled, such as "
                        "a restart, an update, a provider session reset, or a device or timer in the "
                        "house.")
    p = ["<!doctype html><html lang=en><meta charset=utf-8>"
         "<meta name=viewport content='width=device-width,initial-scale=1'>"
         f"<title>WiFi drop-out report</title><style>{CSS}</style>"]
    if demo:
        p.append("<div class=demo>EXAMPLE ONLY: this report uses made-up data.</div>")
    p.append(f"<h1>{title}</h1>" + "".join(f"<p>{x}</p>" for x in paras))
    if rows:
        def med(k):
            v = [float(r[k]) for r in rows if r[k]]
            return f"{statistics.median(v):.0f} ms" if v else "n/a"
        total = sum(o["end"] - o["start"] for o in outages)
        p.append(f"<p class=dim>Watched for {length(watched)}. {len(outages)} drop-out"
                 f"{'' if len(outages) == 1 else 's'}{', ' + length(total) + ' offline in total' if outages else ''}. "
                 f"{blips} momentary glitch{'' if blips == 1 else 'es'} (one or two missed checks) not "
                 f"counted. Typical response: eero {med('gateway_ms')}, internet {med('internet_ms')}.</p>")
        key = "".join(f'<span><i style="background:var(--{g})"></i>{NAMES[g]}</span>' for g in NAMES)
        p.append("<h2>When it happened</h2><div class=key>" + key +
                 '<span><i style="background:var(--track)"></i>Monitored, working</span></div>'
                 + timeline(rows, outages))
        p.append("<p class=dim>Each row is one night, noon to noon. Blank areas weren't monitored.</p>")
    if outages:
        p.append("<h2>Every drop-out</h2><div class=scroll><table><tr><th>Started<th>Lasted"
                 "<th>Where it broke<th>Details</tr>")
        for o in reversed(outages):
            d = datetime.fromtimestamp(o["start"])
            p.append(f"<tr><td>{d:%a} {d.day} {d:%b}, {clock(d)}<td>{length(o['end'] - o['start'])}"
                     f"<td>{NAMES[o['group']]}<td>{html.escape('. '.join(o['notes']))}.</tr>")
        p.append("</table></div>")
    tmp = path.with_suffix(".tmp")
    tmp.write_text("\n".join(p), encoding="utf-8")
    try:
        tmp.replace(path)
    except OSError:
        pass  # open in another program on Windows; next minute will do
    return title, outages


def demo_logs(log_dir):
    """Three made-up nights with a provider drop near 2:10 am and one WiFi drop."""
    rnd = random.Random(4)
    today = datetime.now().replace(hour=22, minute=0, second=0, microsecond=0)
    for back, minute, secs in ((3, 251, 190), (2, 247, 245), (1, 258, 160)):
        t = (today - timedelta(days=back)).timestamp()
        begin, stop = t, t + 9 * 3600
        while t < stop:
            m = t - begin - minute * 60
            state = "ACCESS" if 0 <= m < secs else "OK"
            if back == 2 and 0 <= t - begin - 390 * 60 < 40:
                state = "HOME"
            home = state == "HOME"
            append_row(log_dir, dict(zip(FIELDS, [
                f"{t:.1f}", f"{datetime.fromtimestamp(t):%Y-%m-%d %H:%M:%S}", state,
                "" if home else f"{rnd.uniform(2, 6):.1f}", "",
                f"{rnd.uniform(8, 14):.1f}" if state == "OK" else "", int(state == "OK"),
                "wifi", int(not home), "" if home else "Home", "" if home else "aa:bb:cc:00:11:22",
                "" if home else rnd.randint(70, 85)])))
            t += INTERVAL if state == "OK" else FAST_INTERVAL


def main():
    ap = argparse.ArgumentParser(description="Find out what causes WiFi drop-outs.")
    ap.add_argument("--report", action="store_true", help="rebuild and open the report")
    ap.add_argument("--demo", action="store_true", help="open an example report")
    ap.add_argument("--hours", type=float, help="stop automatically after this many hours")
    ap.add_argument("--logs", type=Path, default=HERE / "logs", help="where to keep logs")
    ap.add_argument("--no-open", action="store_true", help="don't open the browser")
    a = ap.parse_args()
    if a.demo:
        report = HERE / "example-report.html"
        with tempfile.TemporaryDirectory() as d:
            demo_logs(Path(d))
            title, _ = write_report(Path(d), report, demo=True)
    else:
        report = HERE / "report.html"
        if not a.report:
            try:
                monitor(a.logs, report, a.hours)
            except KeyboardInterrupt:
                print()
        title, _ = write_report(a.logs, report)
    print(f"\nResult: {title}\nReport: {report}")
    if not a.no_open:
        webbrowser.open(report.as_uri())


if __name__ == "__main__":
    sys.exit(main())
