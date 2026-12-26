# WSJT-X Remote

Run FT8 and FT4 contacts from your phone. A small program on the WSJT-X PC serves a web page that
lists who is calling, answers them, calls CQ, changes band and stops transmitting. WSJT-X itself
stays unmodified, and it does the logging.

**Keep it on your home network.** Anyone who can reach the page and has a paired phone can key your
transmitter. Don't forward its ports (8073 and 8074) to the internet.

## Use it

You need Windows and WSJT-X (tested with 3.3.0 beta 14). Download `WSJT-X-Remote.exe` from the
[latest release](https://github.com/ckoval7/wsjtx-remote/releases/latest). There is nothing to install.

1. In WSJT-X, open File > Settings > Reporting and tick "Accept UDP requests". In the View menu, turn
   on Band Buttons if you want to change band from the phone.
2. Start WSJT-X Remote. Its icon appears in the system tray, grey until it hears WSJT-X.
3. Left-click the icon for the address to open on your phone and the pairing code.

The exe keeps its log, paired phones and HTTPS certificate in `%LOCALAPPDATA%\WSJT-X Remote`.

## Pounce on a hard-to-get station

Tap **Pounce** beside a station, or type its callsign. The page then follows that station's contacts and
calls it as soon as it sends CQ, 73, RR73 or RRR. While it works someone else, your transmitter stays off.
It keeps trying until you work the station, give up, press Stop Tx or change band. It only calls while a
phone is connected, and it ends after ten minutes without one.

## With GridTracker

Both can run at once, with no settings to change. WSJT-X can only report to one program on a port, so
this one passes everything on to GridTracker and hands GridTracker's replies back. `app/relay.py`
explains how. Any other program that listens for WSJT-X on all of the PC's addresses works the same way.

## Run it from source

Double-click `WSJT-X Remote.cmd`. The first start makes a `.venv` and installs what it needs.
To see messages in a console window instead of the tray, run `python app\helper.py` in that `.venv`.
From source, the private files stay in `app`, and `.gitignore` keeps them out of commits.

## Build and test

    pip install -r app/requirements.txt pyinstaller
    pyinstaller wsjtx-remote.spec

    pip install -r tests/requirements.txt
    python tests/run.py

The tests use a simulated WSJT-X and never touch a radio. They need Linux with Google Chrome,
OpenSSL and `certutil`. GitHub Actions runs them on each pull request. On `main` and version tags it also builds the exe on
Windows, checks that it starts, signs it and sends it to VirusTotal ([docs/signing.md](docs/signing.md)).
To try an exe from another branch, start the Build workflow by hand on the Actions page.

To publish a release, set the version in `app/version.py`, merge that to `main`, then tag it:

    git tag v0.1.0
    git push origin v0.1.0

## Data from others

- `app/data/cty.dat` is the country file by Jim Reisert, AD1C. Its licence is beside it.
- `app/data/us_states.txt` was worked out from US Census Bureau boundaries.
