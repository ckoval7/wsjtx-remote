# WSJT-X Remote

**Work FT8 and FT4 from your phone, anywhere in the house.** WSJT-X keeps running on your shack PC. Your phone
shows who is calling CQ, and a tap answers them. WSJT-X still runs the contact and logs it.

<p>
  <img src="docs/images/list.png" width="24%" alt="Stations calling CQ, strongest first, each with its country, signal report and distance">
  <img src="docs/images/contact.png" width="24%" alt="A contact in progress, showing the messages sent and received">
  <img src="docs/images/pounce.png" width="24%" alt="Waiting for a station that is busy working someone else">
  <img src="docs/images/waterfall.png" width="24%" alt="The waterfall, with Tx and Rx markers and a button to find a clear spot">
</p>

<sub>Screenshots use simulated stations.</sub>

## What you can do

- **Answer stations.** The list shows only stations you can call now: those sending CQ, or RR73 at the end of a
  contact. The strongest come first, each with its country or US state, distance and bearing.
- **Skip the ones you have.** Stations already in your WSJT-X log on this band are left out of the list.
- **Call CQ** and pick from whoever answers. The phone buzzes and beeps when someone calls you.
- **Line up the next contact.** Tap a station during a contact and it is called when that one ends.
- **Pounce on a busy station.** The app waits until it is free, then calls it. [More on this below](#pounce).
- **Find a clear frequency** on a live waterfall, and set your Tx and Rx.
- **Change band**, or **stop transmitting** at once.

Contacts are logged without another tap: when WSJT-X opens its Log QSO window, the app presses OK for you.

## What you need

- A Windows PC running WSJT-X, already set up and working with your radio. The app was developed with Windows 11
  and WSJT-X 3.3.0 beta 14, and other versions are untested. It doesn't run on Mac or Linux.
- An Android phone with Chrome, on the same home network as the PC. Other phones and browsers are untested.

> [!WARNING]
> **Keep it on your home network.** A paired phone can key your transmitter. Don't forward the app's ports
> (8073 and 8074) to the internet. You are still the control operator, so follow the rules of your licence.

## Get started

1. **Set up WSJT-X.** In File > Settings > Reporting, tick **Accept UDP requests** and **Prompt me to log QSO**.
   Leave the UDP server at 127.0.0.1, port 2237. In the View menu, turn on **Band Buttons** if you want to
   change band from the phone.
2. **Get the app.** Download `WSJT-X-Remote.exe` from the
   [Releases page](https://github.com/ckoval7/wsjtx-remote/releases) and run it. There is no installer. You can
   also [run it from source](docs/development.md#run-it-from-source).
3. **Check the tray icon.** It is grey until the app hears WSJT-X, then turns to colour. If Windows Firewall
   asks, allow the app on private networks.
4. **Pair your phone.** A window on the PC shows an address and a 6-digit code. Open the address on the phone
   and enter the code. Left-click the tray icon to see them again.

To start the app each time you sign in, right-click the tray icon and choose **Start with Windows**.

### Put it on your home screen

This is optional. It lets the page be installed like an app and keep the screen on. Tap **Set this up as an app** at the
bottom of the page and follow the steps. You will be asked to trust a certificate made by your own PC, which
only works for addresses on home networks.

## Pounce

Some stations are always busy with someone else. Tap **Pounce** beside one, or type its callsign. The app follows its
contacts and calls it as soon as it sends CQ, 73, RR73 or RRR. It also calls when the station is itself calling
others and has had no answer twice in a row. While it works someone else, your transmitter stays off.

If the station moves to another spot on the waterfall, Rx follows it. Tx follows too, unless Hold Tx Freq is on.

**One tap can lead to many transmissions.** The app keeps trying without asking again until you work the
station, tap Give up or Stop Tx, or change band or mode. Stay near the radio while it is on. It never starts a call
without a phone connected, and it ends after ten minutes without one.

It doesn't handle DXpeditions that use Fox/Hound or SuperFox mode.

## If your phone drops off

A transmission started from the phone stops within about 45 seconds of the phone losing its connection. The
page reconnects by itself.

## Common questions

**Does it change WSJT-X?** No. It uses WSJT-X's own network messages and presses its buttons for you. Keep
WSJT-X open, with Tab 1 of its Tx messages showing.

**Can I use GridTracker too?** Yes, at the same time and with no settings to change. The app passes on
everything WSJT-X reports. This should also work for other programs that listen for WSJT-X on all of the PC's addresses.

**Can I use it away from home?** Not on its own. It is built for a home network.

**The phone says it can't hear WSJT-X.** Check that WSJT-X is open and its UDP server settings match step 1.

**The band won't change.** Stop transmitting first, and check that Band Buttons is on in WSJT-X's View menu.

**Where are my files?** The log, paired phones and certificate are in `%LOCALAPPDATA%\WSJT-X Remote`. Your
contacts stay in WSJT-X's own log.

Something else? [Open an issue](https://github.com/ckoval7/wsjtx-remote/issues). The tray menu's
**Open the log** shows what happened, which helps to find the cause.

## For developers

[docs/development.md](docs/development.md) covers running from source, the tests, builds and releases.

## Credits and licence

WSJT-X Remote is released under the [MIT licence](LICENSE). It is a separate project from
[WSJT-X](https://wsjt.sourceforge.io/wsjtx.html) and is not made by its developers.

- `app/data/cty.dat` is the country file by Jim Reisert, AD1C. Its licence is beside it.
- `app/data/us_states.txt` was worked out from US Census Bureau boundaries.
