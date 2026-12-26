# WSJT-X Remote

Run FT8 and FT4 contacts from your phone. A small program on the WSJT-X PC serves a web page that
lists who is calling, answers them, calls CQ, changes band and stops transmitting. WSJT-X itself
stays unmodified, and it does the logging.

**Keep it on your home network.** Anyone who can reach the page and has a paired phone can key your
transmitter. Don't forward its ports (8073 and 8074) to the internet.

## Use it

1. In WSJT-X, open File > Settings > Reporting and tick "Accept UDP requests". In the View menu, turn
   on Band Buttons if you want to change band from the phone.
2. Start WSJT-X Remote. Its icon appears in the system tray, grey until it hears WSJT-X.
3. Left-click the icon for the address to open on your phone and the pairing code.

The exe keeps its log, paired phones and HTTPS certificate in `%LOCALAPPDATA%\WSJT-X Remote`.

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
OpenSSL and `certutil`. GitHub Actions runs them, then builds the exe on Windows and checks that it starts.
On `main` and version tags it can also sign the exe and send it to VirusTotal:
see [docs/signing.md](docs/signing.md) to set that up.

## Data from others

- `app/data/cty.dat` is the country file by Jim Reisert, AD1C. Its licence is beside it.
- `app/data/us_states.txt` was worked out from US Census Bureau boundaries.
