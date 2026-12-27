# Working on WSJT-X Remote

## Run it from source

You need Windows and Python 3.12 or newer. Double-click `WSJT-X Remote.cmd`. The first start makes a `.venv`
and installs what it needs. To see messages in a console window instead of the tray, run
`python app\helper.py` in that `.venv`.

From source, the log, paired phones and certificate stay in `app`, and `.gitignore` keeps them out of commits.

## How it fits together

- `app/tray.py` is the program people start. `app/helper.py` serves the phone page and handles pairing.
- `app/wsjtx.py` reads and writes WSJT-X's UDP messages. `app/station.py` keeps track of the contact and
  carries out what the phone asks for. `app/hunt.py` follows a station you pounce on.
- `app/screen.py` presses WSJT-X's own buttons through Windows UI Automation, for what UDP can't do.
- `app/spectrum.py` makes the waterfall from the radio's audio, and `app/relay.py` shares WSJT-X with GridTracker.
- `app/web` is the phone page.

## Test

    pip install -r app/requirements.txt -r tests/requirements.txt
    python tests/run.py

The tests use a simulated WSJT-X and never touch a radio. They need Linux with Google Chrome, OpenSSL and
`certutil`. GitHub Actions runs them on each pull request.

## Build the exe

On Windows:

    pip install -r app/requirements.txt pyinstaller
    pyinstaller wsjtx-remote.spec

On `main` and version tags, GitHub Actions also builds the exe, checks that it starts, signs it and sends it
to VirusTotal ([signing.md](signing.md)). Small changes can go to the `dev` branch first, which doesn't start a
build when it is updated. To try an exe from any branch, start the Build workflow by hand on the Actions page.

## Publish a release

Set the version in `app/version.py`, merge that to `main`, then tag it:

    git tag v0.1.0
    git push origin v0.1.0
