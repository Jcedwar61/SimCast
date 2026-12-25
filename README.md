<p align="center"><img src="simcast/assets/icon-256.png" width="160" alt="SimCast"></p>

# SimCast: live TV commentary for your sim race (Windows 10/11)

SimCast gives your sim race the television treatment. While you drive, a commentary booth calls the race live
in your headphones: the start, overtakes anywhere in the field, battles, pit stops, fastest laps, cars in
trouble, the final lap and the finish. It covers **the whole race**, not just you, and follows your race the
way a broadcast follows a driver in the story. Rally stages get rally coverage, against the clock, and stock
car races get a NASCAR broadcast.

SimCast is a standalone Windows app. It's built on the foundation of [SimCoach](https://github.com/Jcedwar61/SimCoach)
(the live voice coach), but **doesn't need SimCoach installed**. The two run side by side without talking over
each other: while SimCoach's coach or crew speaks, the booth drops under them and comes back up after
(*Settings → Voices → When SimCoach talks*; SimCoach 6.13 or later).

### Download
* **[Download SimCast-Setup.exe](https://github.com/Jcedwar61/SimCast/releases/latest/download/SimCast-Setup.exe)**
  (Windows 10/11, 64-bit): a standard setup wizard. No admin rights needed. It installs SimCast for your
  Windows account, then gets Python and SimCast's packages (a few minutes, once). Start menu and desktop
  shortcuts; uninstall from *Settings → Apps* (your settings are kept). If Windows SmartScreen appears,
  choose *More info → Run anyway* (the app isn't code-signed). SimCast tells you when a newer release is out
  and can install it for you.
* **[Latest release and checksums](https://github.com/Jcedwar61/SimCast/releases/latest)**
* **Linux / Steam Deck:** [install-simcast-wine.sh](install-simcast-wine.sh) installs SimCast into the sim's
  own Proton prefix (see below).

### What's new in 1.23
* **The AI booth can be free.** Groq and OpenRouter join Google Gemini as providers with a free tier: make a key on
  their site (no card needed), paste it in *Settings → AI*, and the booth talks for nothing. **Free AI goes first**
  (a switch in *Settings → AI*, on by default): Groq answers the big moments, Gemini writes the conversations and the
  race reports. Free tiers have limits, so when one is used up the next free one takes over, and a paid key (OpenAI,
  DeepSeek, Claude) only if you've added one. Switch it off to have your paid AI answer first, as before. Only have
  paid keys? Nothing changes.
* **Every session gets its own show.** The race after qualifying, and a race you restart, now get their intro, start,
  winner and podium; before, the booth could stay silent for a restarted race.
* **Fewer wrong calls:** a pause no longer looks like a crash, places changed in the pits aren't overtakes, penalties
  and safety cars aren't missed between updates, stages already run aren't announced when you join a NASCAR race late,
  and a good deal of wording is put right.
* **Formation laps, safety cars and photo finishes are called properly:** a formation lap isn't the start, nobody is
  "fighting" or setting fastest laps behind the safety car, a pass on the line decides the winner, laps the sim doesn't
  count aren't best laps, and the booth stays on air until the podium and your car are home.
* **Big fields are followed properly:** with cars swapping places all the time, a pass or a finishing position further up
  could be missed or called wrong. A car that drops out no longer turns up in the order again, and when everybody
  leaves after the race the booth signs off instead of starting a new show.
* **The AI booth reads out only the words:** no "asterisk", "(laughs)", emojis or "Ben:" when a model writes them, and a
  reply that's cut short still airs the lines that are whole.
* **Pausing works in every sim:** F1, Forza, EA WRC and DiRT Rally 2.0 send nothing while they're paused, and SimCast
  took that for the end: the race started again, or a rally stage never got its finish. Now it carries on (with the game
  on the same PC). And while a game is paused or closed, the booth waits instead of talking on.
* **Less repetition:** in a quiet race the booth no longer says the same line about your car over and over.
* **A slow or dead voice service doesn't hold up the booth:** a stand-in says the line within seconds, and a big
  moment cuts in at once even while another line's voice is still being made. An AI service that stalls is passed over
  for the next one.
* **Your settings are safer:** a settings file SimCast can't read is kept (as *config.json.bad*) instead of being
  written over, scrolling the settings page no longer changes the drop-downs, a changed F1 or Forza port works
  without a restart, and SimCast closes fully when you close it.
* A driver swap in ACC changes the name on air, a stage restarted in AC Rally starts over, and the captions window
  comes back onto the screen when its monitor is gone.
* Real races from Historic Roster: files from its earlier versions are read again.
* **Chatterbox voices are gone.** A commentator who had one goes back to the default voice.

### What's new in 1.22
* **Claude joins the AI booth.** Add an Anthropic key in *Settings → AI* and Claude can call the race, write the
  booth's conversations or the race reports, like OpenAI, Gemini and DeepSeek (and take over when one of them is
  down). It uses Claude Opus 5.5 with light thinking, so reactions arrive while the moment is still on screen;
  Claude Sonnet 5.5 and Claude Haiku 5.5 are quicker and cheaper if you pick them. If Claude's safety check
  declines a request, Anthropic answers it with another Claude model in the same request.
* **Chatterbox voices, free and on your own PC.** Run a Chatterbox server (the open-source expressive voice from
  Resemble AI) and type its address under *Settings → Voices*: its voices join the lists, and each line's mood and
  the size of the moment set how much emotion goes in. No key, no cost per word; your graphics card does the work.
  A **second server** is optional (say, one on your processor's spare cores): the big calls go to the main one,
  the chatter in quiet spells to the second, and either takes over when the other is busy or off. A line that
  isn't ready in time is spoken by Kokoro.

### What's new in 1.21
* **Timed races get their finish.** In a race against the clock (most ACC races, timed iRacing and Assetto Corsa
  races) the booth now calls the last lap and the winner whoever wins it, with the podium, the wrap-up and the recap.
  Before, they only came when you won it yourself.
* **A replay no longer restarts the race.** Watching a replay in Assetto Corsa or ACC, or a moment's hiccup reading
  a sim, used to make the booth start the race over; it now picks up where it was.
* **Team and endurance races:** a driver swap keeps the car's grid slot, pit stops and best lap. Rival names saved
  by Excel keep their accents (Pérez, Räikkönen), and a cut-in no longer waits for the voices of the lines it cuts.
* **Your API keys are encrypted** in SimCast's settings, for your Windows account only (keys saved by an older
  SimCast are encrypted the next time you save).
* **Safer Twitch chat:** a viewer can't slip instructions into the booth by quoting its own prompt, the booth's
  answers to chat go through the same moderation check before they're said, and while that check can't run, chat
  waits rather than going through unchecked.
* **Safer setup:** SimCast fetches one fixed, checksum-checked version of uv and of every Python package, and the
  Linux/Steam Deck script installs the latest release, checked against its published checksum. The setup wizard is
  now built from source by GitHub for each release. When SimCast switches on ACC's broadcasting, it uses a password
  of its own, not ACC's well-known default.
* A Historic Roster file SimCast can't make sense of is ignored instead of breaking the window.

### What's new in 1.20
* **SimCast on your SimHub dashboards.** The new **SimCast Booth** dashboard puts the booth on any SimHub screen
  (a phone or tablet, a USB display, a second monitor or an overlay): ON AIR or OFF AIR, who's talking and what
  they're saying as they say it, the lap and the flag, the booth's running order with your car and the battles marked,
  your place and the gaps either side, and your hotkeys. A *Transcript* screen has the conversation so far and a
  *Controls* screen the buttons.
* **The booth's buttons in SimHub:** the SimCast plugin for SimHub adds skip the line, booth on/off air, talk about
  me, Driving/Stream and NASCAR as SimHub actions, for any button SimHub knows, and every value as a property for your
  own dashboards (`[SimCastPlugin.Line.Text]`).
* Get **SimCast-SimHub.zip** from this release, close SimHub and run *Install-SimCastForSimHub.ps1* from it. In
  SimCast, *Settings → Stream → SimHub* is on by default and says when SimHub is reading the booth. Only programs on
  this PC can reach it.

### What's new in 1.19
* **AI booth fix for OpenAI.** With an OpenAI key and the model on *Automatic*, the booth's conversations picked a
  "pro" model that OpenAI only offers through a different API, so every one failed ("This is not a chat model" in
  the log) and the booth fell back to stock lines. SimCast now skips those models; conversations use the newest
  full-size chat model instead.

### What's new in 1.18
* **Real races from Historic Roster.** When Historic Roster (a race launcher for Assetto Corsa that recreates real
  races: real grids, real cars, real tracks) sets up a race, the booth knows the real one behind it. The real event
  becomes the race's name (unless you've typed one), the opening takes you back to the real day and says whose seat
  you're in, and the AI booth talks about the real grid, the real pole and the race-day weather.
* **No spoilers.** The real result stays out of the commentary until your race is over; then the wrap-up compares the
  two ("a different story to 2006, when Schumacher won it"). *Settings → Booth → Real result* chooses after the
  finish, any time or never; *Real races* switches it off.
* **On the start screen:** the race Historic Roster has set up, before Assetto Corsa is even running.
* Works with any Historic Roster race, whatever SimCast calls the track on air. Nothing changes for other races.

### What's new in 1.17
* **A new look.** SimCast's window has been redesigned to feel like a modern, polished app: a calm near-black
  interface with smooth rounded buttons and cards, one brand red for what's live or yours, and colour only where it
  means something (each commentator has their own). The timing list shows your car as a tinted row, the commentary
  reads like a clean transcript with the speakers in colour, and the window is sharp on high-DPI screens.
* **Settings, redone:** a sidebar instead of tabs, switches instead of tick boxes, one-click choices for style,
  pronouns, mode and NASCAR. Every page scrolls, so Save is always on screen (the AI page used to run off the bottom).
  The Guide gets the same sidebar and is easier to read.
* **SimCast always opens off air.** The booth stays quiet until you press **Go on air** at the top of the window
  (or your hotkey), every time you start SimCast.
* **Demo mode is gone.** The Demo race button and setting have been removed: SimCast is for your real races.

### What's new in 1.16
* **Forza Motorsport and Forza Horizon:** SimCast now calls your races in Forza Motorsport (2023), Forza Motorsport 7,
  Forza Horizon 5 and Forza Horizon 4, Steam or Microsoft Store/Game Pass. Switch on the game's **Data Out** once
  (IP 127.0.0.1, port 5300; Forza Motorsport: format *Car Dash*) and the booth follows your race: the start, places
  gained and lost, your laps and personal bests, trips off the road and the finish. Forza shares only your car, and
  no track names or lap lengths, so SimCast learns the lap on your first one and spots the end of the race itself.
  Forza Horizon is covered in circuit races, not free roam. The port can be changed in *Settings → Sims* and shared
  with SimHub.
* **Project CARS 2 and Project CARS 3:** the whole field, like Automobilista 2 (they share the same data). Set
  *Shared Memory* to "Project CARS 2" once in the game.
* SimCast finds all five on your PC, and when one is running but sends nothing, the window says which game setting
  to switch on instead of just "Waiting for a sim".
* **Fixed:** a sim whose lap counter moves on before its lap distance (or the other way round) could make the next
  lap look like a big moment, *"Big moment! That's cost ten seconds"*, when nothing had happened.

### What's new in 1.15
* **The track's real name, never the mod's:** on a stream, the booth now says "Daytona International Speedway", not
  the mod's folder (`rt_daytona`) or its tags. In Assetto Corsa, SimCast reads the name the track gives itself (its
  `ui_track.json`, the layout's first), and in every sim the modding team's tags, brackets and version numbers are
  taken out (`Daytona International Speedway [RT] v1.3`, `RT - Charlotte Motor Speedway`, `Iowa Speedway (RT)`).

### What's new in 1.14
* **Your OpenAI and DeepSeek keys help off the air too** (*Settings → AI → Write-ups*; Automatic uses DeepSeek,
  the cheapest good writer, then OpenAI):
  * **AI race report:** a minute after each race, the recap gets a written race report, three YouTube title ideas, a
    video description, tags and a social post, written from the result, the highlights and what the booth said.
  * **Season storylines:** after each remembered race, the AI reads the booth's memory and writes the season's running
    stories (a winning streak, a rivalry, a driver in a slump). The booth brings them up next race.
  * **Safer Twitch chat:** with an OpenAI key, every message goes through OpenAI's moderation check (free) before the
    booth sees it.
  * **Test keys:** one click checks every AI key and says what's wrong with any that don't work.

### What's new in 1.13
* **ElevenLabs voices cost half as much:** SimCast now uses ElevenLabs' v4 Turbo model ($0.04 per 1,000 characters,
  against $0.08 for v3), which is v4's expressiveness tuned for speed (about 0.1 s to start speaking), with the
  emotion cues as before. An account that can't use it falls back to v4, then v3, then multilingual v2.
* The cost estimate in *Settings → AI* uses ElevenLabs' current price. A 30-minute race with an ElevenLabs voice on
  the lead commentator only comes to roughly $0.45.

### What's new in 1.12
* **A new look.** SimCast's window now looks like a TV race graphics package instead of yet another dark dashboard:
  black, broadcast yellow and white, condensed capitals (Bahnschrift, built into Windows), slanted graphics, a red
  LIVE tally light, a graphics strip with the track, lap and flag (green flag, caution, checkered flag), a timing
  tower drawn like the one on TV (position boxes, your car in yellow, PIT, FL and FIN tags, an orange marker for
  cars in a battle), the commentators as lower-third name tags, and a checkered stand-by card. The captions window
  is a lower third too, and Settings and the Guide match.
* **Fixed:** the Settings button could be pushed off the right edge of the window. The buttons now fit at any window
  size, with shorter labels when the window is narrow.

### What's new in 1.11
* **More, better American voices, all free.** 16 American Microsoft voices (up from 7), including the four
  newest "most natural" ones (Andrew, Brian, Ava and Emma), and 10 American Kokoro voices that run on your PC
  (up from 6). Each is labelled with its character: passionate, lively, authoritative, friendly...
* **NASCAR races use the most natural ones:** Andrew calls it, Ava analyses it and Emma's on pit road, unless
  you've picked your own voices. OpenAI voices are told to sound like a NASCAR booth.
* **An American voice stays American:** if it can't be reached, its stand-in is an American Kokoro or Google
  voice, not a British one. A line Microsoft's free service drops is tried once more, so it keeps its voice.
* The booth knows every voice's gender now (Aria, Heart, Puck and others were "they"), so the commentators refer
  to each other correctly.

### What's new in 1.10
* **Lanes in NASCAR mode (Assetto Corsa with CrewChiefEx):** CrewChiefEx shares where every car is on track, so
  SimCast learns the groove from where the field drives and knows who's low and who's high. The booth calls it:
  *"Underneath Moretti goes Okafor!"*, *"around the outside for fifth"*, *"side by side for the lead, Okafor on the
  bottom, Moretti up top"*, *"three-wide for fifth!"*, and the AI booth gets the lanes as facts. On road courses
  it's side by side without low and high. (iRacing doesn't share the other cars' positions, so there the lanes
  stay the booth's read.)

### What's new in 1.9
* **NASCAR mode sounds like a NASCAR broadcast now, not a road race.** Close gaps are in car lengths (*"three car
  lengths back"*, *"right on the back bumper"*), laps are speeds (*"a one ninety-one mile an hour lap"*), and passes
  are runs and lanes (*"gets the run... side by side... and clears for fifth"*). Lead changes are counted, moves
  into the top five and top ten are called, wrecks are wrecks, and retired cars are *"headed to the garage"*. Pit
  road reports spots gained or lost under caution. The quiet laps get an oval booth's segments: the running-order
  rundown, clean air and dirty air, tires falling off on a long run, laps led, how many cars are left on the lead
  lap, the stage, your fuel window and a check-in on you. The side chat is American too (donuts, not biscuits),
  and the AI booth gets a full NASCAR booth's style guide: car numbers, tight and loose, aero push, two tires or
  four, track position, restart lanes.
* **Your-car-only races end properly** (Assetto Corsa without CrewChiefEx, AC EVO): the booth signs off with your
  result and the recap is written, with your real finishing place.

### What's new in 1.8
* **NASCAR mode:** stock cars (iRacing's NASCAR Cup, Xfinity and Truck cars, ARCA, Late Models, Legends,
  Modifieds, Assetto Corsa's stock car mods) and oval tracks (in Assetto Corsa, by the track's name and layout) get
  an American oval broadcast. *"Green flag! Green flag!"*, cautions (and the one
  for the stage break), restarts with the front row, the free pass for the first car a lap down, **stages** with
  the stage winner and who scores stage points, **laps led** and how many leaders, and *"headed to Victory Lane"*.
  The booth talks the part everywhere else too: pit road, the pace car, tires, the checkered flag, *"Byron in the
  number 24"*, and the AI booth is told to call it like a NASCAR booth. American voices take over for these races
  unless you've picked your own. The **NASCAR button** at the top of the window switches it on or off for the race
  you're in (or the next one), straight away and without losing the race so far, and there's a hotkey for it too.
  *Settings → Booth → NASCAR mode* is the default (Automatic, On or Off), with the laps the stages end on (empty:
  about 30% and 60% of the distance). In Assetto Corsa, the CrewChiefEx app
  gives the booth the whole field (stages, laps led); AC has no full-course cautions, so no restarts there.
* **CrewChief and Assetto Corsa:** with CrewChief installed, SimCast now puts its CrewChiefEx app into Assetto Corsa
  itself (if CrewChief hasn't yet) and switches it on, so the booth sees every car. The window says so when AC is
  running without it.
* **Assetto Corsa track and car names** are said as names (*"Bristol Motor Speedway"*, not *"bristol_motor_speedway"*).

### What's new in 1.7
* **Race name:** type the event's name in *Settings → Booth* and the booth announces the race by it, along with
  the track: *"Hello and welcome to the 2026 Las Vegas Grand Prix, here at Las Vegas Strip Circuit..."* They
  name it again when they call the winner and the result, the AI booth works it in, and the race recap is named
  after it. Leave it empty and they just use the track.

### What's new in 1.6
* **New licence:** SimCast is now licensed under the [PolyForm Noncommercial License 1.0.0](LICENSE) instead of MIT. It stays free to use, share and change for any noncommercial purpose; commercial use needs the author's permission. Nothing else changes.

### What's new in 1.5
* **A booth with a personality you choose:** *Settings → Commentary → Style* sets the whole feel in one click:
  **TV broadcast**, **Late-night stream** (looser, chattier, the odd swear word) or **Mates down the pub**
  (unhinged, sweary, all about you). *Fine-tune* has the details: personality (Professional, Loose, Unhinged),
  swearing on or off, how often they wander into random conversations, how chatty, who they follow.
* **Emotion:** every line has a feeling from the racing and the conversation: excited at a pass, angry at a clumsy
  lunge, gutted when a race ends early, tense in a close fight, amused or annoyed at each other. The voices change
  pace, pitch and volume to match; OpenAI voices are told how to say each line, and the new **ElevenLabs** voices
  (your key) get the mood as an emotion cue.
* **Driving mode:** the booth holds back while you brake into a corner, race a car within a second or go off,
  stops a side conversation when someone gets alongside, and catches up on the next straight. *Stream* is the
  full show.
* **Hotkeys on your wheel:** a key or a wheel/button-box button for Skip this line, Booth on/off air, Talk about
  me and Driving/Stream (*Settings → Sims*).
* **The booth remembers:** results, wins and streaks, contact and lead changes between drivers, and each
  commentator's prediction record are kept between races: *"These two made contact at Spa last time out."*
* **League roster:** a spreadsheet with each driver's number, team, pronouns, sponsors and how to say their name:
  *"the number 12 Porsche"*. Without one, drivers are "he" or "she" when the first name makes it clear and "they"
  when it doesn't.
* **Sponsors:** the race's title sponsor, yours and other drivers' (or made-up ones), worked in the way TV
  booths do.
* **More from the sims:** iRacing's temperatures, sky, track wetness, car numbers, teams, tyres and incident
  points; Le Mans Ultimate and rFactor 2's temperatures, cloud, tyres, car numbers and penalties; ACC's car
  numbers. Your fuel per lap is worked out, and the AI argues strategy with all of it.
* **Real AI conversation:** quiet spells wait for the AI instead of a stock line, and a good conversation runs on
  for a few exchanges. A **second AI** (DeepSeek, Gemini or OpenAI) can write the conversations while the first
  answers the big moments, and each job gets the right model automatically: the quickest for reactions, the best
  writer for conversations. Reactions are **streamed**: the first line is spoken while the AI is still writing
  the rest. *Settings → AI* shows a **rough cost** per race.
* **For streamers** (*Settings → Stream*): captions as an **OBS browser source**; the booth **answers Twitch chat**
  in its own words (read without logging in, never read out word for word); and a **post-race recap** with the
  result, **YouTube chapters**, highlights and the full timestamped transcript.
* **Fixes:** every pit stop is timed now (the pit lane compared stops only against the ones called on air); the
  captions window grows to fit long lines.

### What's new in 1.4
* **Updates itself:** SimCast checks GitHub for a newer release when it starts and every 12 hours. A new version
  shows a bar at the top of the window: *Install update* downloads the setup wizard, checks it against the SHA-256
  published for the release and runs it (it closes SimCast and updates it in place; your settings are kept).
  *What's new* opens the release notes and *Not now* skips that version. Nothing is installed until you click.
  *Settings → About* has the switch and a *Check now* button.
* **SimCoach from the setup wizard:** SimCast-Setup.exe has a new option, *SimCoach: live voice coach and race
  crew* (unticked). Tick it and setup also installs the latest [SimCoach](https://github.com/Jcedwar61/SimCoach)
  from its GitHub release, checked against the published SHA-256 before it runs. The two stay separate apps.
* **One voice model for both:** if SimCoach has already downloaded the Kokoro voice model (about 115 MB), SimCast
  uses that copy instead of downloading it again, and the other way round. Python and the packages were shared
  already.
* **Ready for newer SimCoaches:** the link that drops the booth under the coach now understands newer versions of
  SimCoach's message as well as today's, so updating one app never breaks the other.

### What's new in 1.3
* **A booth with opinions:** Ben and Kate make calls on the fights in front of them, with a reason from the lap
  times, and the other one pushes back. *"I think Okafor keeps this. Okafor was four tenths faster last time
  round."* *"I don't know. Okafor has had a mirror full of Lindqvist for a while now. Mistakes come from that."*
* **And they remember them:** a prediction stays on the record until the race settles it, mid-race or at the flag:
  *"All right, Kate, you called that one."* *"I'm only going to mention it once."* A call that's slow to come off
  gets a bit of stick (*"How's that prediction looking?"*), and a fight decided by a pit stop or a spin credits nobody.
* **Answers that add something:** instead of stock remarks, the second voice brings a number: who was quicker on the
  last lap and by how much, laps left, places gained since the grid. The same fact isn't given twice running.
* **Mia is part of the booth:** the big stops are thrown down to the pit lane by name, and Mia times every stop and
  compares it to the best so far, answers the booth's questions, argues strategy with Kate and hands back. Several cars pitting at
  once are one report from the lane, not a string of single lines.
* **Side conversations:** between stories the booth drifts off the way a real one does, but always about what's on
  screen: what it's like in the car with someone filling your mirrors, the race in numbers, who Kate would swap seats
  with, who wins it (with dinner riding on it), what it's like in the pit lane during a stop, what you should be
  thinking from your place. Each one at most once a race, and never in the opening scramble, the last lap or a caution.
* **Callbacks:** the booth ties the race together (*"That's the car that gained two places at the start, Ben."*).
* **AI booth:** a new brief built on how IMSA, GT World Challenge and WEC booths talk. The AI sees the calls on record
  and the stop times, and quiet spells take different shapes: a real question answered with a number, a debate, a
  callback, a throw to the pit lane, or a side conversation.
* **Earlier:** a booth that works a story between two voices with very little dead air (1.2), and runs alongside
  SimCoach, dropping under the coach or crew while they talk (1.1; *Settings → Voices → When SimCoach talks*).

### The booth
* **Ben, the lead commentator**, calls the action and runs the show: *"And Okafor takes the lead! Past Moretti, and
  into first place!"*
* **Kate, the analyst**, a former racing driver with opinions: *"No surprise, really. Okafor was three tenths a lap
  quicker than Moretti coming into that."*
* **Mia, the pit-lane reporter**, brings you every stop, and talks back: *"Moretti is back out, in seventh,
  thirty-one seconds in the pit lane. That's one point four seconds slower than Carter's stop, which is still the
  one to beat."*

They work a story the way a television booth does: it gets opened, argued over, followed while it lasts and paid
off when it breaks, with somebody usually proved right. Nobody holds the floor for long, and there is always
another thread running somewhere in the field.

Names and voices are yours to change. Each speaks in their own voice and gets faster, higher and louder as the
moment gets bigger; when something big happens, the lead cuts in, the way it does on TV.

### Every sim SimCast supports
| Sim | Coverage |
| --- | --- |
| Le Mans Ultimate, rFactor 2, iRacing, Automobilista 2, Project CARS 2 and 3, RaceRoom | the whole field |
| F1 25 | the whole field, plus the game's own collisions, penalties and safety car |
| ACC | the whole field, through ACC's broadcasting API (SimCast switches it on), plus ACC's accident events |
| Assetto Corsa | the whole field with the CrewChiefEx app, else your car |
| AC EVO | your car (it doesn't share the others) |
| Forza Motorsport, Forza Motorsport 7, Forza Horizon 5 and 4 | your car, through the game's Data Out (Forza Horizon: circuit races) |
| EA SPORTS WRC, DiRT Rally 2.0, AC Rally | rally stages: splits against your best run on that stage, moments, damage, the stage time and new bests |

iRacing also gives the booth the temperatures, sky, track wetness, car numbers, teams, tyres and incident points;
Le Mans Ultimate and rFactor 2 the temperatures, cloud, tyres, car numbers and penalties; ACC the car numbers.

SimCast **finds the sims installed on your PC** (every Steam library, iRacing, EA app installs) and lists them on
its start screen, each marked ready or with the one thing still to do. It picks the coverage by itself. *Your car only* means TV-style coverage of your session: places gained
and lost, the gap to the car ahead closing, pressure from behind, trips off the track, your laps and the finish.
For the sims you have installed, SimCast switches on what they need (EA WRC, DiRT Rally 2.0 and F1 25 telemetry,
ACC's broadcasting port, Assetto Corsa's CrewChiefEx app), backing up what it changes. The settings it can't
make (the shared memory setting in Automobilista 2 and Project CARS, Forza's Data Out) are in the built-in guide.

### Voices (free, like SimCoach's)
* **Microsoft neural voices**: natural and quick; the default.
* **Kokoro**: high-quality neural voices that run on your PC, offline after a one-time download.
* **Google** voices.
* **OpenAI** voices (with your OpenAI key): every line is spoken with its own direction and feeling.
* **ElevenLabs** voices (with your ElevenLabs key): the voices on your account, the most emotional of all; each
  line's mood goes in as a cue (*[excited]*, *[sighs]*, *[laughs]*).

The free voices can only change pace, pitch and volume, so "angry" mostly sounds faster and louder; OpenAI
and ElevenLabs voices carry real emotion.

Pick a voice for each commentator, and where it plays: **Settings → Voices → Play on** (headset, speakers,
VR headset). If a voice's service can't be reached, the line is spoken by Kokoro, then Google, then Windows'
own voice: the booth never goes silent.

### AI commentary (optional)
The booth calls every moment from its own lines, instantly. Add a **free** key from **Groq, Google Gemini or OpenRouter**, or a
paid one from **OpenAI, DeepSeek or Anthropic (Claude)** (Settings → AI), and the booth writes its own conversation from the live race: the analyst answers the lead's
calls and argues with them, the pit reporter is brought in when the stops are the story, quiet spells become a real
back-and-forth (a debate, a question, a side conversation), predictions are remembered and settled, and there's a
proper sign-off. With two keys, a **second AI** writes the conversations while the first answers the big moments
(*Settings → AI → Conversations*; Automatic uses a free one, or else DeepSeek, when it has a key). **Models are picked automatically**
for each job: the quickest good one for reactions (streamed, so the first line is spoken while the rest is still
being written) and the strongest writer for conversations; you can choose another from the list. With more than
one key, it moves to another provider if one is down or at its limit. **Free AI goes first** unless you switch that
off: paid keys then only step in when the free ones can't answer. (Google may use what's sent to Gemini's free tier to
improve its products; SimCast sends race data, not your settings or keys.) The AI only gets the race data, the booth's memory of
earlier races and strict rules: no invented facts, drivers by name, no repeats. *Settings → AI* shows a rough cost
for the race so far.

### Real races from Historic Roster
When Historic Roster (a race launcher for Assetto Corsa) sets up a recreation of a real race, the booth knows the
real one behind it: the event (as the race name, unless you've typed one), the date, the real grid and pole,
and the race-day weather. The AI booth talks about the real day, and once your race is over the
wrap-up compares it with what really happened (*Settings → Booth → Real result*: after the finish, any time or
never). The start screen shows the race Historic Roster has set up. Nothing changes for other races.

### Built-in guide
The **Guide** button opens a guide to everything: getting started, setting up each sim, voices and sound, AI,
every setting, streaming, Linux and troubleshooting. It opens by itself the first time.

### Streaming
* **OBS captions** (*Settings → Stream*): a page on your PC for a Browser source, transparent, each line in the
  speaker's colour. Or tick **Captions window** for a small always-on-top window that grows to fit each line.
* **Twitch chat:** type your channel and, with an AI key, the booth answers the odd message in a quiet spell, in
  its own words (*"Kate, someone in chat says you're wrong"*). Chat is read without logging in, nothing is
  posted, and abuse, spam, links and attempts to make the booth say something are ignored.
* **Recap:** after each race, a file with the result, YouTube chapters ready to paste, the highlights and the
  whole transcript, timestamped from lights out (plus an offset for when your stream started).
* Add the *Play on* device to OBS to put the booth on stream; *Driving* mode keeps it out of your way when you're
  the one racing.

### SimHub dashboard
<p align="center"><img src="simhub/dashboard/preview.png" width="720" alt="The SimCast Booth dashboard in SimHub"></p>

The **SimCast Booth** dashboard puts the booth on any SimHub screen (a phone or tablet, a USB display, a second
monitor or an overlay): ON AIR or OFF AIR, who's talking and what they're saying as they say it, the lap and the
flag, the booth's running order with your car and the battles marked, your place and the gaps either side, and your
hotkeys. A *Transcript* screen has the conversation so far and a *Controls* screen the buttons; when SimCast isn't
running, the dashboard says so.

The **SimCast plugin for SimHub** gives SimHub the booth's buttons as actions (*SimCastPlugin.SkipLine*,
*ToggleOnAir*, *TalkAboutMe*, *ToggleDriveMode*, *ToggleNascar*) to bind to any wheel or button-box button in
*Controls and events*, and every value as a property (`[SimCastPlugin.Line.Text]`, `[SimCastPlugin.OnAir]`...) for
your own dashboards.

Download **SimCast-SimHub.zip** from the [latest release](https://github.com/Jcedwar61/SimCast/releases/latest),
close SimHub and run *Install-SimCastForSimHub.ps1* from it; then start SimHub, enable the SimCast plugin when it asks
and open *Dash Studio → SimCast Booth*. *Settings → Stream → SimHub* in SimCast is on by default (port 8687, this PC
only). [simhub/README.txt](simhub/README.txt) has the details.

### Linux and Steam Deck
Sims share their live data inside their own Wine prefix, so SimCast must run in the same prefix as the game:
```
./install-simcast-wine.sh --game lmu        # or --appid N for any Steam game, or --prefix DIR for plain Wine
./install-simcast-wine.sh --list            # the known sims
```
It finds the game's Proton prefix and Proton build, installs SimCast there silently, and makes
`~/.local/bin/simcast-<game>.sh` plus a menu entry. Start the game, then SimCast. The installer needs no
PowerShell (SimCast.exe gets uv, Python and the packages itself). The script opens the same setup wizard as on
Windows (`--silent` skips it). Under Wine the Kokoro voices are off (NumPy can crash some Wine versions;
`SIMCAST_WINE_KOKORO=1` switches them on); the Microsoft, Google and OpenAI voices work.

## For developers
```
sim_cast.py                  entry point (--console, --test, --no-voice, --setup)
simcast/sims.py              the sim readers (adapted from SimCoach) with the whole field (Frame.field); Forza's Data Out
simcast/acc_broadcast.py     ACC's broadcasting API client
simcast/race.py              the race model: timing loops, gaps, overtakes, battles, pit stops, incidents
simcast/solo.py              one-car coverage and rally stages (best runs in %APPDATA%\SimCast\stages.json)
simcast/director.py          what goes on air, when, and what gets cut off
simcast/writer.py            the instant lines, in three voices
simcast/ai.py, providers.py  the AI booth; Groq / Gemini / OpenRouter (free), OpenAI / DeepSeek / Claude, a model for each job, streamed reactions
simcast/claude.py            Claude, through Anthropic's own SDK
simcast/persona.py, banter.py  pronouns, personality, emotion, sponsors, outbursts and random conversations
simcast/cockpit.py           driving mode: quiet while the driver is busy
simcast/hotkeys.py           keyboard and wheel-button hotkeys
simcast/memory.py, roster.py  the booth's memory across races; the league roster (CSV)
simcast/stream.py, recap.py  OBS captions page, Twitch chat; the post-race recap
simcast/simhub.py            the SimHub link: the booth's values for the SimHub plugin, and its buttons
simcast/eleven.py, usage.py  ElevenLabs voices; the cost estimate
simcast/audio.py             voices (Microsoft, Kokoro, Google, OpenAI, ElevenLabs), fallback, playback, interruptions
simcast/detect.py            the supported sims installed on this PC (Steam libraries, iRacing, EA app)
simcast/gamesetup.py         EA WRC, DiRT Rally 2.0, F1 25, ACC and Assetto Corsa set up for SimCast
simcast/gui.py, guide.py     the window, settings, captions window, the guide
simcast/history.py           the real race behind a Historic Roster race (%APPDATA%\SimCast\race_context.json)
simcast/update.py            the update check and the checksum-verified installer download
simcast/link.py              the SimCoach link (the booth drops under the coach)
simcast/demo.py              a fictional 12-car race for the tests
simcast/licenses/            SimCast's licence (PolyForm Noncommercial) and third-party notices
tools/launcher/              SimCast.exe (Go): build_launcher.sh
installer-source/            SimCast-Setup.exe (NSIS, 64-bit): tools/installer/build_installer.sh
simhub/plugin/               the SimCast plugin for SimHub (C#, .NET Framework 4.8): dotnet build -c Release
simhub/dashboard/            the SimCast Booth dashboard: tools/simhub/build_simhub.py writes it (and the plugin's
                             property list) from simcast/simhub.py; --preview draws it
```
Tests: `tools/run_tests.sh` (add `--gui` for the real window under Xvfb; the Tests workflow runs that on every pull
request);
`tools/installer/wine_check.sh` installs, runs and uninstalls SimCast under Wine.

Build: `tools/launcher/build_launcher.sh` (Go and go-winres), then `tools/installer/build_installer.sh` (NSIS and
7-Zip). Neither SimCast.exe nor SimCast-Setup.exe is kept in git: the *Build Windows binaries* workflow builds both
from source for the release and for the Windows installer test. The launcher fetches one pinned uv, checksum-checked;
the Python packages are locked with hashes in `sim_cast.py.lock` (after changing the dependencies in `sim_cast.py`:
`uv lock --script sim_cast.py`). On Windows, `tools/installer/nsis64.ps1` fetches a 64-bit NSIS (the setup and the winget package are x86-only)
and prints the folder for PATH.

Releasing: set `APP_VERSION` in `simcast/app.py`, run `tools/simhub/build_simhub.py` (it stamps the version into
the SimHub plugin), add a "What's new" section here, merge to main, then run the Release workflow on main. It runs
the tests, builds SimCast.exe, SimCast-Setup.exe and **SimCast-SimHub.zip** from main's source and publishes a
release tagged `vX.Y` with **SimCast-Setup.exe** attached under exactly that name: installed copies' update check and SimCoach's setup wizard
both look for it, and both check the download against the SHA-256 GitHub shows for the asset.
