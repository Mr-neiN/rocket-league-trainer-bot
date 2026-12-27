# rocket-league-trainer-bot

A bot that hopefully adapts to your gameplay to make you better

| Bot | What it is | Level |
| --- | --- | --- |
| **Rival** | [Nexto](https://github.com/Rolv-Arild/Necto), a trained bot, held just above your level | up to about Grand Champion |
| **Nemesis** | a simple hand-written bot that targets your habits | far weaker |

Built on [RLBot v5](https://rlbot.org). For offline matches only.

## Install (on the Windows PC you play on)

1. Install Rocket League.
2. Download **Source code (zip)** from the
   [latest release](https://github.com/Mr-neiN/rocket-league-trainer-bot/releases/latest),
   unpack it, and double-click **`install.cmd`**.
3. Turn Easy Anti-Cheat off for Rocket League. Online play needs it back on.
4. In the game's video settings, turn vsync off and cap the frame rate at 120 or
   240. Nexto was trained at 120 and plays worse at uneven rates.

The installer puts everything in `C:\Users\you\adaptive-bot` and gets what is
missing: [uv](https://docs.astral.sh/uv) (which brings Python), the bots' packages
and [RLBot](https://github.com/RLBot/core). It detects Epic or Steam and adds a
**Rival** shortcut to your desktop. It downloads about 200 MB and takes 1.2 GB of
disk. Your progress is kept when you install a newer version.

### Updates

Rival updates itself: while its page is running, it looks for a newer
[release](https://github.com/Mr-neiN/rocket-league-trainer-bot/releases) when it
starts and every six hours, and installs it once Rocket League is closed. It takes
well under a minute unless new packages are needed. The version is at the bottom of
the page, and `last-update.log` in the installed folder says how the last update
went. A release that fails is tried again after a day.

An update replaces the bots' files, including changes you made to them or to the
matches. To update by hand instead, add `AUTO_UPDATE=0` to `.env` in the installed
folder, restart Rival (sign out and in), and run a newer version's `install.cmd`.
Version 1.0.0 cannot update itself, so install a newer one by hand once.

To publish an update, change `VERSION`, push, and make a release whose tag is that
version, such as `v1.2.0`. Only a release with a higher number is installed.

To choose for yourself: `install.cmd -Folder D:\bots\rival -Launcher Steam`.
To set up a copy where it is, without RLBot or a shortcut, run `setup.ps1` instead.

## Play

Open **Rival** on your desktop. It shows a page at <http://localhost:8080> where
you start and stop matches and see the score, Rival's level and your coach report.
Only this PC can open it. It keeps running unseen until you sign out of Windows.

Or without the page, in the installed folder:

    .\venv\Scripts\python run.py 1v1        you against Rival
    .\venv\Scripts\python run.py 2v2        you and a Rival against two Rivals
    .\venv\Scripts\python run.py friend     you and a friend against two Rivals
    .\venv\Scripts\python run.py nemesis    you against Nemesis
    .\venv\Scripts\python run.py 1v1 7      the same, but 7 minutes long
    .\venv\Scripts\python run.py drill      practise getting back in time

### Start matches from Steam

Close Steam (Steam menu, Exit), then run this in the installed folder:

    .\venv\Scripts\python src\steam.py

It adds 1v1, 2v2, the friend match and the drill to your Steam library, also if you
own Rocket League on Epic. Started this way, Rocket League runs under Steam, so
Steam can handle your controller. Close Rocket League first if it is already open.

Matches last 5 minutes: for another length, change the number at the end of the
launch options in the entry's properties. Steam shows the match as running until
you close Rocket League. `src\steam.py remove` takes the entries out again.

### Start matches in a game that is already open

A match can only join a Rocket League that was opened with RLBot's launch options.
A game that a match opened has them, so leave it open and start the next match from
the page. To open the game yourself first, add this to its launch options in Epic or
Steam, on one line:

    -rlbot RLBot_ControllerURL=127.0.0.1:23233 RLBot_PacketSendRate=240 -nomovie

Then open Rocket League with Easy Anti-Cheat off, wait for the main menu, and start a
match from the page. Take the options out again to play online.

Without them, on Epic, starting a match closes the open game and opens it again.
On Steam, close the game yourself first.

### Drill: get back in time

Choose it on the page, or run `run.py drill`. You start caught upfield while Rival
attacks your goal, ten times, on both sides of the pitch. A try counts as saved if
you get between the ball and your goal and do not concede within 12 seconds; it
ends sooner if you win the ball and clear it, or if somebody scores. Scoring
yourself counts as saved too.

You also see how long you took to get back. Every session has the same ten starts,
shuffled, against Rival at the same fixed level (40%), so you can compare your
scores. Drills do not change Rival's level or your coach report, and only finished
ones are saved, in `profiles\drills`.

### Match length

Choose 1 to 60 minutes on the page. The game itself only knows 5, 10 and 20; for
other lengths Rival keeps the time in an unlimited match and shows what is left
below the game's own clock. Only time in play counts. When time is up the match
ends at once, without waiting for the ball to land; if it is a draw, the next goal
wins. The result counts for Rival's level and your coach like any other.

### The page in a container, on another machine

The page can also run in Docker, for example on a home server. Rocket League still
runs on the gaming PC, which has to be on, with **Rival** opened once.

1. On the gaming PC, open **Rival** once: it writes `HELPER_TOKEN` to `.env` in the
   installed folder. Add `HELPER_BIND=` with this PC's address in your private
   network, restart Rival (sign out and in), and allow port 8765 in the Windows
   firewall for that network only.
2. On the server, put this next to `compose.web.yaml` in a file called `.env`:

       HELPER_TOKEN=the same token
       HELPER_URL=http://the-gaming-pc:8765
       WEB_BIND=0.0.0.0
       WEB_PASSWORD=a password of your own

3. `docker compose -f compose.web.yaml up -d`, then open port 8080 on the server.
   Any user name works with that password.

There is no encryption, so keep both ports inside your home network or a private one
such as Tailscale. Never forward them to the internet.

### With a friend

Your friend plays in split-screen on your PC: start the friend match, then they
press Start on a second controller and join Blue. Online, they can do the same
through [Parsec](https://parsec.app), which streams your screen to them. The coach
only watches you, but your 2v2 level moves with the results you get together.

## How Rival finds your level

It starts at 60% and moves after every goal and match, aiming to win about 58% of
matches. 1v1 and 2v2 have separate levels, saved between matches. Below full
strength it makes decisions less often (every 0.07 to 0.2 seconds) and picks its
best move less strictly. In 2v2 your teammate plays at the same level as the
opponents, so the result comes down to you.

It cannot go above 100%. To always face full strength, set `FIXED_SKILL = 1.0` in
`src/difficulty.py`.

Rival also learns which of two kickoffs works better against you (1v1 only).
Everything else it does is Nexto's own decision, so it does not target your
weak spots the way Nemesis does.

## Your coach

Rival also records how you play and tells you what to work on first. The report
is on the Rival page, and appears after each match you start from the command line.
To print it at any time:

    .\venv\Scripts\python src\coach.py          what to learn next
    .\venv\Scripts\python src\coach.py --all    every measurement too

It needs about 8 minutes of play in a mode (two matches) and looks at your last
10. It compares you with Nexto at full strength (about Grand Champion) in even
games, and also shows how the goals against you came about.

- It only judges things that went clearly with stronger play when Nexto met a
  weaker copy of itself: time without boost, small pads, speed, position behind
  the ball, 50/50s, shots on target, aerial touches and kickoffs, plus standing
  still in 2v2 and wall touches in 1v1.
- A gap has to be larger than luck would explain. Even so, a player as good as
  Nexto would get a needless tip in roughly one report in ten.
- It cannot see decisions, such as whether a challenge was wise, or how well you
  play with a human teammate.
- The benchmark comes from simulated matches between bots. People play
  differently, so treat it as a pointer and check it against your replays.
- Matches against Nemesis are not counted: it is too weak to compare.

## See what they have learned about you

    .\venv\Scripts\python src\scouting.py

Left and right are from your side. Files are kept in `profiles`; delete one to
make the bot forget. Keep that folder when you install a newer version.

## Try it in Docker

Rocket League cannot run in a container, so this shows the bots in simulated
physics instead: Rival plays a stand-in player, finds its level, and the coach
writes a report. It takes about a minute, plus the first build.

    docker compose run --rm demo
    docker compose run --rm demo python tests/demo.py 2v2 10 0.8

The second line sets the mode, the minutes and the player's level (0 to 1). To run
the tests in the container: `docker compose run --rm tests`.

## Tests

    uv pip install --python venv\Scripts\python.exe -r requirements-tests.txt
    .\venv\Scripts\python -m pytest

Rival's tests use RocketSim, an accurate copy of the game's physics, in an arena
built from known dimensions (`tests/arena.py`). `tests/strength.py` measures how
strong each level is, and `tests/measure_reference.py` makes the coach's benchmark. Nemesis's tests use a much cruder simulator.

## Credits and licence

Nexto is by Rolv, Soren and the Necto contributors; the RLBot v5 version is by
[VirxEC](https://github.com/VirxEC/NectoFamily). The files in `nexto`, and
`src/rival.py`, which builds on them, are under
[CC BY-NC-SA 4.0](nexto/LICENSE): credit them, share under the same terms, and
no commercial use.
