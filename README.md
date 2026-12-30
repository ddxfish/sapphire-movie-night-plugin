# Movie Night

A Game Room game: your films and shows, from folders you pick on the Sapphire
machine or on a NAS, played in the app with her on the couch. She watches the file
itself: on her clock she is shown a sheet of frames of the stretch since her
last line with its dialogue, and says what she'd say out loud.

It needs a Sapphire with the `media` and `browser` route options and the
ghost rail (2.18). The film is read with PyAV, which Sapphire's
speech-to-text already brings: no `ffmpeg` program is needed.

## Adding films

Open the game. **+ Folder** opens a picker that starts at the usual places on
the Sapphire machine (your home folder, `/mnt`, `/media`, the drives on
Windows) and walks into folders by clicking: no path is typed. **Add this
folder** puts it on the shelf with every video file in it, five folders deep.
Files are read in place: nothing is copied, moved or written. The ✕ on a
source takes it off the shelf and leaves its films alone. What Sapphire kept
for those films goes with it: their copies, subtitle files you added for
them, the subtitle tracks she read and what she heard.

### Films on a NAS

**+ NAS** adds a folder of a network share (SMB: a NAS, a Windows share,
Samba) with nothing mounted on the Sapphire machine. Do this once first:

1. Settings > Plugins: switch on **Network shares (SMB)** and press its
   Install button (one small package).
2. System > Devices > **+ Add Device** > **Network share**: the server's name
   or address, a user and a password that may read the films.

Then **+ NAS** on the shelf walks the server's shares and folders like
+ Folder does, and **Add this folder** puts its films on the shelf. With
several shares set up it asks which one first. The login stays with the
device: Movie Night never sees or stores it.

A film on a NAS behaves like one on a disk here: it streams to your browser
through Sapphire, its `.srt` beside it or the track inside it is read, she
is shown her frames from it, and a film your browser can't play gets a copy
(the copy is made on the Sapphire machine and kept there, as below). Reading
a text track from inside a film means reading the whole file once over the
network: on a slow link that takes a while, once.

A NAS that is off shows on the shelf as "not answering" (hover for why); the
other sources keep working, and its films are back when it is. A big share is
walked behind the shelf: the first time it reads "being read…" until its
films are in, and after that the shelf shows what the last walk found while
the next one runs (new films show within a minute or two). The folders a NAS
keeps for itself (`#recycle`, `@eaDir`, `#snapshot`, `$RECYCLE.BIN`) are
passed over.

It needs a Sapphire newer than 2.18.2 (the one that has the files door for
devices). On an older
one + NAS says so. A Jellyfin library as a source is the next build.

## What plays

Everything PyAV can read. A film your browser plays as it is (H.264 with AAC
sound, mostly) streams straight from its file. One it can't play gets a
**copy** made on the Sapphire machine:

- **H.265 picture** (or anything else the browser doesn't show): the picture
  is redone as H.264, on the graphics card when the machine has an NVIDIA one
  (`h264_nvenc`), else on the processor. Taller than 1080 is scaled to 1080.
- **AC3, DTS or TrueHD sound**: redone as AAC stereo. When the picture is
  H.264 already it is copied untouched and only the sound is redone, which
  takes seconds.
- **A file whose frame times are out of order** (some `.mp4` rips: every
  player shows them at about 14 frames a second, with a stutter): found when
  the film is opened, and its picture is redone, which puts the times back.
  The stage says so.

The film starts a few seconds after the copy does and plays while the rest is
made; the stage bar says how far the copy has got, and you can jump anywhere
inside that. A whole copy is kept, so the next time the film starts at once.
One copy is made at a time: starting another film ends an unfinished one.

A copy that stops before its end (it failed, Sapphire restarted, another film
took the one place) keeps what it had made, so the film on your screen goes
on to there. A line over the film says so when it happens, and when the film
gets to the end of what was made the stage offers **Make the copy again**: that
starts it over from the film's beginning and takes you back to where you were
once it has got that far (a few minutes on a graphics card). A copy cannot be
continued from the middle yet. For a long film it is worth opening it once
before the evening and letting its copy finish.

Copies are the one large thing this plugin writes. They live in
`user/game-room/library/movie-night/cache/copies` (never in a backup), and
the gear's **Room for copies** caps their total size (20 GB to start): past
it, unfinished copies go first, then the copy played longest ago. How big one
is:

- picture redone (H.265 and the like): 2 to 9 GB for two hours;
- only the sound redone (an H.264 film with DTS, AC3 or TrueHD: every
  Blu-ray's own picture): the copy keeps the picture as it is, so it is as
  big as the film, 20 to 35 GB for a Blu-ray's.

No copy is started unless the disk has room for it and 3 GB to spare, and one
being made stops itself when the disk gets down to 2 GB: Sapphire's own files
are on that disk. The original is never touched.

Sound in 5.1 or 7.1 is folded down to stereo and kept from clipping. The
film's own track is the one kept: English or untagged, not a commentary.

A browser that says it plays a codec and then shows a black picture (Brave on
Linux with H.265 does) can't be caught by asking it. The 🔁 at the top right
of the film is for that: "no picture or no sound, make a copy". It is
remembered for that codec in that browser.

Not done yet: HDR films are copied without tone mapping, so their colours
look washed out (to you and in her frames).

She is not affected by what your browser plays. She watches the file on the
Sapphire machine.

Seeking works. Keys when the stage has focus: Space play/pause, arrows ten
seconds, F fullscreen, M mute, T talk.

## What she is shown, each time

- **Her own turns** (every few minutes of film, the gear's two numbers): the
  film's name, where it is and how long it runs, ONE picture (a sheet of six
  frames spread over the stretch since her last line, each stamped with its
  film time), and the dialogue since her last line with a time stamp a
  minute.
- **A line you speak** (the talk button, or T) **or type**: the same sheet for
  the last stretch, your words, the film's name and place, and the dialogue
  she has not been shown yet. Every line of yours puts her own next turn off
  by a fresh gap, so a line of yours without the picture would leave her
  blind for as long as you kept talking: they all carry it. Unlike her own
  turns, the sheet of a line of yours is kept in the chat with that line
  (about 100 KB each, and the last few ride along on the next turns): an
  evening of a hundred lines is some 10 MB of chat. The room's "send frames"
  switch off sends your lines without one.
- The room's "send frames" switch turns the pictures off for all three.
- **When you skip** to another place in the film, ahead or back, she is shown
  the film from where you landed: no lines or frames of what you skipped
  over. She is told you skipped (from where, to where), and her own next line
  waits the shortest gap from the landing, so she takes the new place in
  before she speaks.

## Tuning how she watches

Two boxes in the room's sidebar, under **Identity**, are hers to wear in
Movie Night. Both come filled in; change either and it is yours (a dot marks
it, the arrow gives the shipped one back).

- **costume line**: who she is on the couch and what she comments on. It rides
  her prompt for the whole session. This is the place for "tease me about my
  taste", "point out continuity mistakes", "stay quiet during dialogue", "talk
  about the cinematography".
- **what she is asked**: the last line of each turn she takes on her own. It is
  the last thing she reads before she speaks, so it shapes a single line more
  than anything else: its length, whether it is a reaction or a remark.

As shipped, both tell her not to recap: you are watching the same film. If she
still retells the plot, the model is leaning on the dialogue it was just shown;
shorten "what she is asked" further ("A few words. A reaction, never a
summary.").

## Subtitles, and her ears

Where her dialogue comes from, in this order. The first three also show on
screen. **CC** on the stage says which one a film is using.

1. **A file you add for that one film.** CC > Add a subtitle file: `.srt`,
   `.vtt`, `.ass` or `.ssa`. It is kept on the Sapphire machine for that very
   file and wins over what the film came with. CC > Remove my file takes it
   back.
2. **A text track inside the file** (most mkv files have one): the full
   English or untagged track first. Reading it means reading the whole file
   once, seconds on a disk and longer over a network; it is kept after that.
   A file beside the film stands in until it is read. If the file cannot
   be read just then (a NAS that did not answer), CC says so and it is tried
   again by itself; she is not switched to listening for it.
3. **A subtitle file beside the film** with the same name. Tags after the
   name count when each one is a language or a flag: `name.en.srt`,
   `name.eng.sdh.srt`, `name.pt-br.vtt`. `Alien.Resurrection.srt` is not
   `Alien.mp4`'s. UTF-8, UTF-16 and cp1252 files are read. A release's own
   folder is read too: `Subs/` (or `Subtitles/`) beside the film, where a
   file with the film's name counts, a season's `Subs/<episode name>/` counts,
   and, when the film is the only video in its folder, the best file by its
   own name counts (`2_English.srt`: full before forced, a file that says
   English first, then one that names no language, then the folder's order;
   a sample or a trailer beside the film is not counted as a second film).
4. **She listens.** A film with none of those, or with picture subtitles only
   (a Blu-ray's own, PGS, which can't be read), has its sound put through
   Sapphire's speech-to-text (Settings > STT), thirty seconds at a time, a
   little ahead of where the film is. An engine that gives words without
   times (every one but faster-whisper) places a stretch's words at its end,
   so her lines can run up to half a minute behind with those. What she is shown says the lines were
   heard, not read: names and odd words may be off, and who says what is not
   marked. What was heard is kept, so a second evening with the film hears
   nothing twice. No subtitles show on screen for these.

When she listens is the gear's "A film with no subtitles": with
speech-to-text on this machine (the default), with whatever speech-to-text is
set (a cloud one is paid for by the minute, and a film is two hours of them),
or not at all. "On this machine" means the engine runs here or on your own
network; one pointed at a server elsewhere counts as a cloud one. A private
session's film is never sent to a cloud engine, and that is asked again
before every thirty seconds of sound is handed over, so making a session
private mid-film stops it there. With
speech-to-text off she goes by the picture alone, and the board says why.
While a film is being listened to, the wake word and the mic share the same
engine and may wait a few seconds for a stretch to finish.

Turning subtitles off in the player's own menu hides them from you only.

## Her part

- **Her own lines.** Her clock counts seconds of film that actually played.
  When a random stretch between the gear's two numbers has gone by (two to
  seven minutes to start) she gets one picture, a sheet of frames spread over
  the stretch since her last line, each with its film time, and the dialogue
  of that stretch, so she follows the whole film and not a window of it. The
  gear sets how many frames (six to start, 0 for none). A stretch with more
  talk than fits loses its earliest lines and says so. The stage bar shows
  about how long until her next line.
- **Silence by construction.** Paused, at the shelf, with the tab closed or
  the film stalled, no film goes by, so she has no turn. Nothing holds her
  clock back, because nothing runs it but the film.
- **Her clock is the film's.** In the room's sidebar this game's Cadence reads "per event". Leave it there: set
  to a timer she would speak with nothing playing, so the server does nothing then and the board says why.
- **Just ask her.** Every message you send in the chat carries the film's
  name, where it is and the lines since her last line, so "what are we
  watching?" has an answer. On the shelf she is told no film is playing.
- **Hold to talk.** Hold **T** or the 🎤 and speak. Your words go to her with
  the frames of the last stretch, and her clock starts again once she has
  answered. If she was mid-line, your words (spoken or typed) wait their turn
  in the chat's own queue and go when she is done, in the order you sent them.
- **Her voice.** The 🔊 at the top right of the film is the room's own voice
  switch. It starts off in a browser that has never turned it on, and then
  her lines only show as words. The film ducks under her voice (the gear:
  30% to start).
- **Her hand on the player.** Tick **include movie tools** under the session's
  toolset (the room's sidebar) and she gets one tool, `movie_control`: play,
  pause, skip to a place ("+30", "-90", "1:02:30"), volume, and where the film
  is. Ask her ("pause it", "go back a minute") and she does it; a word over
  the film says so ("She paused the film."). The tool is not on the Toolsets
  page: it means nothing outside a film, and the tick is its one way in, for
  that session. A skip she makes is told to her as her own. While the film is
  paused she is shown nothing and says nothing of her own, so it stays paused
  until one of you presses play. Needs a Game Room that knows the tick
  (Sapphire 2.18.4); on an older one the tick is simply not there.
- **A turn that failed** is said over the film, and the stretch she missed is
  shown to her again: after 30 seconds of film, then less and less often
  while it keeps failing. After three in a row the board says what usually
  cures it. The one that used to end an evening is a model loaded with a
  smaller context than Sapphire's **Context Limit** (Settings > LLM). A
  Sapphire newer than 2.18.2 reads the real size from the server's refusal,
  sends that turn again smaller and carries on; on an older one, set the
  limit to what the model's server really loaded, before the film.
- **Room for the film in her head.** Her own turns keep no picture in the
  chat: each sheet is seen once. The chat grows by the dialogue, about 150
  tokens a film minute, so two hours is about 20,000 tokens, plus what the
  two of you say (the sheets of your own last few lines ride along too). A model loaded
  with 32k or more holds a whole film; a 16k one forgets the first half. A
  small toolset for this chat (the room's sidebar) leaves more room. Under
  the shelf, the closed line "How much of a film she keeps in view" says
  what the model holds, what her prompt and tools take of it on every turn,
  and about how much film that leaves, as her last turn measured it.
- **Continue.** Where you are is saved to the session every fifteen seconds
  and when you leave; the shelf offers to continue. When the credits roll she
  gets the word, and when the session ends she writes it up.

## On a board's screen

A satellite whose screen takes her voice and face as one stream (the AI
speaker board, the pendant) can show the film itself, with its sound: the
server reads the film, and sends the board a second of sound at a time with
the frames that fall in it, about ten a second at the board's own size
(320x240 on the speaker board, roughly 0.5 to 0.8 Mbit/s over its WiFi). She
watches along exactly as she does with a film in the browser, and
`movie_control` works the board's film.

**📺 on the film** puts it on a board (the button shows when a board that can
take it is online; with several, you pick one). The page then becomes the
remote: Pause/Play, 30 seconds back and ahead (Space and the arrow keys too),
and **Back to this screen**, which brings the film back here at the board's
place. Leaving the room leaves the film on the board, and the room opens as
its remote again; the shelf button (⏏) takes it off the board. Her own lines
only come while the room is open somewhere: her clock is the room's.

**Her own lines** come out of the board, laid over the film's sound, with the
film turned down under her (the gear's "Film volume while she speaks"). They
arrive two or three seconds after they are made: the board holds that much of
the film ahead.

**The board's own buttons** (board firmware 1.1.0, Sapphire 2.18.4). The film
is all you see until you tap the picture once. The tap shows what the seven
places of the glass do; a tap on one does it:

```
┌────────┬──────────────────┬────────┐
│  +30   │      Leave       │ Vol +  │
│        ├──────────────────┤        │
├────────┤       Talk       ├────────┤
│  -30   ├──────────────────┤ Vol -  │
│        │   Pause / Play   │        │
└────────┴──────────────────┴────────┘
```

The words go after four seconds, and stay while the film is paused. Volume is
the board's own speaker. **Leave** takes the film off the board: its own page
comes back, and the film waits in the session where it was. When the film
ends the board's own page comes back too, and the board stays the film's for
three more minutes (her last words, your "what did you think?"); then what is
said at it lands where it always did.

**Talking to her there.** Tap **Talk**. The film pauses, "listening..." shows
across its foot, and the board's own microphone listens until you stop
talking. What you said goes to her in the film's session, with the frames of
the last stretch (a glance: nothing of it is kept in the chat) and the film's
lines. The film waits only for your question: it goes on as her turn begins,
and her answer comes over the film's sound like her own lines do. Say "pause
it" and she pauses it with her tool (tick **include movie tools**), and it
stays paused; paused, the board says her answer by itself. A tap and no
words: the film goes on after a few seconds. The board's wake word and its
own button work over a film too: the film's sound stops for your question and
the film goes on when her turn begins. Stopping HER (her stop, "stop" said in
a room) drops what was left of her line and leaves the film playing. While the film is on a board, anything
said at that board lands in the film's session, whatever chat the board is
set to, and her face leaves that board alone (a board lent to an app).

The routes behind it: `cast` (`POST` with `session`, `device`, `id`, `t`;
`DELETE` with `session`; `GET` lists the boards and what is on one) and
`cast/do` (`action`, `to`, `level`: the remote). Known, and not solved:

- A Sapphire before 2.18.4 cannot lend a board to a film: no 📺 there.
- A board on firmware before 1.1.0 has no buttons: a tap on the middle of the
  picture talks, its light shows her as talking for the whole film, its wake
  word reads the film's sound as her speaking, and a film's last picture
  stays on it until you swipe it away.
- With the room closed in every browser the film plays on, and she says
  nothing of her own. Where the film was is saved by the room's page too: with
  no page open, **Leave** does not move the film's saved place.
- A private session is never shown on a board: the picture and the sound
  cross the house's WiFi without encryption.

## In Docker

The picker walks the folders of the machine Sapphire runs on, which in Docker
is the container: your films are only there if you mount them into it (a
`volumes:` line such as `/path/to/films:/media/films:ro`). A NAS added under
Devices needs no mount; name it by its IP address (a `.local` name does not
resolve inside a container). Copies land in Sapphire's `user/` volume.

## Files

```
plugin.json                      the game, its routes, the ghost hook
games/movie-night/engine.py      the session, the gear, the `_at` verb (where you are)
sources.py                       the sources on the shelf (folders here, folders of a device), ids, the picker
movie_files.py                   a film by its name: ids, titles, the subtitle file beside it; the two kinds of place
eyes.py                          inside a file (PyAV): what it is, the frame sheet, subtitle tracks, its sound as a WAV
ears.py                          a film with no subtitles: its sound through speech-to-text, kept as cues
copies.py                        the copies a browser can play: one job, the cache, the cap
convert.py                       makes one copy (a program of its own, PyAV, HLS; opens a film on a device by itself)
watch.py                         her part: the beat, her clock, what she is shown, a person's turn, what she asks of the player
cast.py                          the film on a board's glass with its sound: the server as the player, her voice mixed in, tap to talk
tools/movie_tools.py             `movie_control`, her one tool (hidden; the session's tick brings it)
routes/files.py                  the board's doors
hooks/ghost.py                   the film's name and lines on a turn you send
app/movie-night.js               the board: shelf, picker, player, beat, duck, talk
app/hls.light.min.js             hls.js 1.7.5 (Apache-2.0, app/hls.LICENSE.txt): plays a copy while it grows
tests/                           pytest; run from this folder (see below)
```

Tests run from the plugin's own folder, with the app's root on the path:

```
cd user/plugins/game-movie-night
PYTHONPATH=<sapphire root> python -m pytest tests -c /dev/null --rootdir=. --confcutdir=. -p no:cacheprovider
```

(`-p no:cacheprovider`: a `.pytest_cache` folder left in a signed plugin stops it loading.)

## What it needs

Sapphire 2.18.3 or newer, with the Game Room on. Films on a NAS: the Network
shares plugin, which comes with Sapphire. Nothing is downloaded when it runs: no posters, no
film database, no subtitles from the net.

## What it uses

| What | From | License |
|---|---|---|
| av (PyAV) | PyPI, installed by pip (Settings > Plugins offers it) | BSD-3 (PyAV itself); its PyPI wheels bundle a build of FFmpeg with GPL parts (x264, x265). Fetched by pip, never shipped here |
| hls.js 1.7.5, light build (`app/hls.light.min.js`) | shipped in this plugin, unchanged | Apache-2.0 (`app/hls.LICENSE.txt`) |
| Pillow, numpy, psutil | already part of Sapphire | HPND / BSD-3 / BSD-3 |

Film files, subtitle files and what speech-to-text makes of a film's sound
are yours and stay on the Sapphire machine (`user/game-room/library/movie-night/`).
This plugin ships no film and fetches none.

## License

This plugin's own code: MIT (`LICENSE`). hls.js keeps its own (table above).
