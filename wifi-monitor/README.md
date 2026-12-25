# WiFi drop-out monitor

Runs overnight on a computer at home and works out where each drop-out happens:
between the computer and the eero, beyond the eero (nbn / provider), or in DNS.

## Use it

1. Put this folder on a computer that can stay on overnight, connected to your eero WiFi.
2. **Windows:** double-click `Start WiFi Monitor.bat`. (It tells you if you need to install Python.)
   **Mac / Linux:** run `python3 wifi_monitor.py` in this folder.
3. Leave the window open, the computer plugged in and the lid open. Turn off any VPN.
4. In the morning press **Ctrl+C** in the window. The report opens. If Windows asks
   "Terminate batch job?", answer N.

`report.html` is also refreshed every minute, so closing the window loses nothing.
Run it for two or three nights: the report combines them and looks for a repeating time.

## Reading the result

| What failed | Likely cause |
|---|---|
| Can't reach the eero | eero, WiFi signal, or this computer. Not the nbn |
| eero answers, nothing beyond it does | nbn, provider, or the cable / port between eero and nbn box |
| Provider's first router answers, internet doesn't | Provider's network |
| Internet answers, names don't resolve | DNS |

A check on one computer can't separate "the eero's WiFi failed" from "this computer's WiFi
failed". Run it on a second computer, ideally cabled to the eero, to settle that.

Other commands: `--report` (rebuild report), `--demo` (example report), `--hours 9` (auto stop).

Logs stay in `logs/` on your computer. Nothing is uploaded; the only traffic is small
pings, connections and test lookups to your router, your provider, 1.1.1.1 and 8.8.8.8.
