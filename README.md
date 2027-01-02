# Movie Night

A Game Room game: your films and shows, from folders you pick on the Sapphire
machine or on a NAS, played in the app with her on the couch. She watches the file
itself: on her clock she is shown a sheet of frames of the stretch since her
last line with its dialogue, and says what she'd say out loud.

It needs Sapphire 2.18.5 or newer. The film is read with PyAV, which
Sapphire's speech-to-text already brings: no `ffmpeg` program is needed.

## Adding films

Open the game. **+ Folder** opens a picker that starts at the usual places on
the Sapphire machine (your home folder, `/mnt`, `/media`, the drives on
Windows) and walks into folders by clicking: no path is typed. **Add this
folder** puts it on the shelf with every video file in it, five folders deep.
Files are read in place: nothing is copied, moved or written. The ✕ on a
source takes it off the shelf and leaves its films alone. What Sapphire kept
for those films goes with it: their copies, subtitle files you added for
them, the subtitle tracks she read and what she heard.

While a folder or a share is being read, the shelf says so: a bar, with how
many videos it has found in how many folders so far. The first read of a big
NAS can take a minute; its films appear when it is done. A shelf of thousands
shows its first 300 rows and the search finds the rest.

### What a folder holds

Every folder you add has a category: **Movies**, **TV**, **Sports**, **Home
videos**, **Ambient** or **Other**. The picker guesses it from the folder's
name (a folder called `TV Shows` is TV, one called `films` is Movies) and you
can say otherwise before you add it, or later with the small menu on the
folder's chip. The shelf's tabs are the categories you use: three folders of
films are one **Movies** tab, however the folders are named. With one category
in use there are no tabs at all.

**TV** is grouped: a show is one row on the shelf and opens to its episodes by
season, in the order they are watched. What says where a file sits is its own
name (`Show.S01E02.Title.mkv`, `Show 1x02 Title.mkv`) or the folders it is in
(`Show/Season 1/`); a `Specials` folder is listed last. When an episode's
credits roll, **Next episode** is one click, on the film and on the shelf. A
search lists episodes one by one.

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

A Jellyfin library as a source is the next build.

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

Copies are the one large thing this plugin writes. They live in Sapphire's
cache folder (`~/.cache/sapphire/movie-night/` on Linux,
`%LOCALAPPDATA%\Sapphire\Cache\movie-night\` on Windows, `user/cache/movie-night/`
in Docker: never in a backup), and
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

- **Her own turns** (every few minutes while the film plays: the min and max
  gap in the sidebar's Cadence): the film's name, where it is and how long it
  runs, ONE picture (a sheet of six frames spread over the stretch since her
  last line, each stamped with its film time), and the dialogue since her
  last line with a time stamp a minute. The sheet is made at the moment of
  her turn, so a line that had to wait is about the film as it is then.
- **A line you speak** (the talk button, or T) **or type**: the same sheet for
  the last stretch, your words, the film's name and place, and the dialogue
  she has not been shown yet. Every line of yours puts her own next turn off
  by a fresh gap, so a line of yours without the picture would leave her
  blind for as long as you kept talking: they all carry it. Unlike her own
  turns, the sheet of a line of yours is kept in the chat with that line
  (about 100 KB each, and the last few ride along on the next turns): an
  evening of a hundred lines is some 10 MB of chat. The room's "show screen"
  switch off sends your lines without one.
- The room's "show screen" switch (Cadence) turns the pictures off for all
  three.
- **When you skip** to another place in the film, ahead or back, she is shown
  the film from where you landed: no lines or frames of what you skipped
  over. She is told you skipped (from where, to where), and her own next line
  waits a fresh gap from the landing, so she takes the new place in before
  she speaks.

## Beside your chat (App View)

Movie Night also opens **beside a plain chat**: on the Chat page, the 🖥 App
View button, Movie Night. The shelf and the player sit in the column next to
the conversation, and the chat is her own (her main chat, with her whole day
in it), not a separate session.

- **Nothing of the game is written into that chat**: it is not marked a
  game's, its model and tools are left alone, and there are no "sit down" or
  end-note rows.
- **While a film is on, what is said there is kept with the film.** Each of
  those bubbles carries a small chip with the film's title: your lines, her
  replies and her own lines on the film's clock. A reminder or another
  machine's line that lands meanwhile is not the film's.
- **When it is over she can fold it**: at the credits she is told she may
  offer to, once you have talked it over. The film's messages then move to a
  transcript chat named after it, and one note she writes herself takes
  their place. Click the chip on any of its bubbles, or type
  `/compact-activity`, to ask her. If nobody does, the night's
  `/compact-daily` folds it.
- **Her clock** is the same timer, armed for as long as a film is on, with
  this game's Cadence settings. **The ⏱ line at the top of the column** says
  what they are and when her next line comes ("her turns: every 2 to 7 min ·
  next in 1:23"); click it and the fields open in a row: her turns (on a
  timer, or none), the min and max gap, whether she is shown the screen, how
  many frames. They are the same settings as the Game Room's sidebar for
  Movie Night, so a change holds in the room and beside every chat, from the
  film's next beat. Every turn in the chat starts her gap again, a
  reminder's too.
- **Her tool for the player** (`movie_control`) is hers while a film is on,
  with no tick to set.
- **She can pick the film herself** when her toolset has `movie_library`
  (see "Her part"): ask her what there is, or for a title, and Movie Night
  opens beside the chat with the film playing.
- **Every line you type while a film is on** carries a frame sheet, as in
  the room. **You can see what she was shown**: the sheet is drawn in your
  bubble, and on her own lines it is on the dim row above her words (the cue
  she was given), with a dashed edge; click it to see it whole. She sees a
  sheet in its own turn only. It is never sent to her again, so it costs its
  tokens once, and it is not one of the pictures "in her view" above the
  composer. A sheet is about 35 KB, kept with the chat.
- **A film left alone comes to rest.** Paused or finished, with nobody
  playing it and nobody talking in the chat for 30 minutes, it is no longer
  kept with the chat: what is said from then on is the plain chat's, with no
  mark and no frames, her clock is gone and her film tool is put away. The
  film stays where it is on its board, and pressing play takes it up again
  as the same activity. (A tab left open on a finished film does not make
  the next morning part of it.)
- **Fullscreen** takes the chat off screen, so her lines show over the film
  there. When her voice is off in this browser, the board says so.
- Switch to another chat and the board opens again for that one; leave the
  Chat page and the film stops (Continue brings it back). Close the tab and
  the film is put away as it goes; a browser that died lets go by itself
  within a minute and a half. A film on a board leaves it when the column
  closes: beside a chat, the column is its only remote.
- A private chat, a chat room and a game's own session keep no film.

## Tuning how she watches

**How often she speaks, and what she sees** is the room's sidebar, under
**Cadence**, for this game (or for one session):

- **her turns**: on a timer, or none (she only answers you).
- **min gap** and **max gap**: each of her own lines waits a random time
  between the two, counted only while the film plays. 120 and 420 seconds to
  start. An ambient session (a fireplace, a concert in the background) wants
  something like 900 and 1800.
- **show screen**: off, and she gets the dialogue only.
- **frames/turn**: how many frames are on the sheet (six to start).
- **frame size**: how wide each frame on the sheet is, in pixels (512 to
  start). Larger reads small text on screen better and costs more tokens.

The pill in the stage bar says when her next line comes ("her turn in 40s"),
"waiting" while the film is paused, and counts her turns that failed.

Until 0.12 the gaps and the frame count were in this game's own gear, and
the gap counted seconds of film. What you had set there is moved to Cadence
the first time 0.12 runs.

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

As shipped they say little, so she sounds like herself: be yourself, don't
retell the film (you are watching it too), a sentence or two, or three or four
when there is something to talk about. And no spoilers: a model has read about
most films, so both tell her to say nothing of what has not happened on screen
yet. If she still retells the plot, the model is leaning on the dialogue it was
just shown; shorten "what she is asked" further ("A few words. A reaction,
never a summary.").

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

- **Her own lines.** Her clock is the room's timer (Cadence, above), and it
  runs only while the film plays. When it runs out (two to seven minutes to
  start) she gets one picture, a sheet of frames spread over the stretch
  since her last line, each with its film time, and the dialogue of that
  stretch, so she follows the whole film and not a window of it. A stretch
  with more talk than fits loses its earliest lines and says so. The room's
  pill shows how long until her next line.
- **Silence when nothing plays.** Paused, at the shelf, or with the film
  stalled, her clock is held where it is, and it goes on from there when the
  film does (half a minute at least, so she does not speak the instant you
  press play). With the tab closed the room's clock is gone with it. While
  you hold T her line waits too.
- **A turn that fails** (a model that is down, a chat longer than the model
  can hold) says so over the film, and its lines are shown to her again next
  time: only a turn that ran counts as read. The room asks less often while
  they keep failing.
- **Just ask her.** Every message you send in the chat carries the film's
  name, where it is and the lines since her last line, so "what are we
  watching?" has an answer. On the shelf she is told no film is playing.
- **The chat over the film.** 💬 in the top bar opens the chat on the right of
  the picture. While a film plays it is the lines only, with no panel behind
  them, and a click between them goes to the film (its volume and bar are
  under there). Drag the two-line grip on its left edge to make it wider or
  narrower; a double click on the grip gives the usual width back.
- **Hold to talk.** Hold **T** or the 🎤 and speak. Your words go to her with
  the frames of the last stretch, and her clock starts again once she has
  answered. If she was mid-line, your words (spoken or typed) wait their turn
  in the chat's own queue and go when she is done, in the order you sent them.
- **What a film cost.** About 45 seconds into the credits a line says what
  the film used in tokens: input (new, and read from the provider's cache)
  and output, over how many of her replies. It stays on the shelf under the
  list. Multiply by your provider's three prices for the cost. It is a best
  effort: it counts her replies in this session since the film was first
  started here, and a provider that sends no usage is said, not guessed.
- **Pause and point.** Pause the film, then ask (typed or spoken): she gets
  the one frame the film stands on, whole (up to 1920 wide), not the sheet of
  small frames. For "who is that?" and "what does that sign say?".
- **Her voice.** The 🔊 at the top right of the film is the room's own voice
  switch. It starts off in a browser that has never turned it on, and then
  her lines only show as words. The film ducks under her voice (the gear:
  30% to start).
- **She picks the film.** Add `movie_library` to her toolset (Toolsets page,
  under Media) and she can see the shelf, search it and put a film on, from
  her own chat: "what could we watch tonight?", "put The Truman Show on",
  "the next episode of Some Show". Movie Night opens beside the chat with the
  film playing, as if you had clicked it: it takes the column from another
  app (not from a game or a film that has something on). A screen that was
  not in front (a phone, a tab behind another window) gets a card under her
  reply instead, **Open beside the chat**: press it within a few minutes and
  the film starts. A browser that has not been clicked yet may want one
  press of play. (A Sapphire older than this opens it only when the column
  is free, and shows no card.) She names a film by its title, with
  S01E03 for an episode; a show with no episode named goes on where you are
  in it. Her lists are capped for a big library: the 30 newest titles of the
  shelf, 25 finds of a search, each saying of how many. The titles of your
  films go to the model she runs on, as the film's own title and lines do
  while you watch. An API key needs "Devices and this machine" to use it
  through her. She cannot start a film beside a private chat.
- **She knows where it can play.** Each time she starts a film she is told
  that her `app_view` tool opens Movie Night again if you closed it or are
  at another screen, that playing it again goes on from where you were, and
  that it can go to a speaker instead. So "bring the movie back up" and
  "put it on the speaker" both work in plain words. (Give her `app_view`
  beside `movie_library` for the first.)
- **Whichever way you talk to her, she sees the film.** Typed, Send, the
  chat's mic button, the wake word: your line carries the frames of that
  moment. (Sapphire asks Movie Night for them when your turn begins; before
  0.17 only a line typed with Enter or Send carried them.)
- **She sends it to a speaker.** "Put Sintel on the speaker by my bed": with
  a satellite that has a screen (see "On a board's screen") she plays the
  film there herself, picture and sound, and nobody has to be at the
  computer: the Sapphire machine is the player. She names the speaker in her
  own words; when two fit, or none, she is told which ones can show a film
  now. Her own lines come through the film's sound, "pause it" and "turn it
  down" work as always, and "turn it off" takes it off (her `stop`), keeping
  your place. A Chat page that is open on that chat shows the film's remote.
  A private chat's film is never sent to a speaker.
- **Her hand on the player.** Tick **include movie tools** under the session's
  toolset (the room's sidebar) and she gets one tool, `movie_control`: play,
  pause, skip to a place ("+30", "-90", "1:02:30"), volume, and where the film
  is. Ask her ("pause it", "go back a minute") and she does it; a word over
  the film says so ("She paused the film."). The tool is not on the Toolsets
  page: it means nothing outside a film, and the tick is its one way in, for
  that session. A skip she makes is told to her as her own. While the film is
  paused she is shown nothing and says nothing of her own, so it stays paused
  until one of you presses play.
- **A turn that failed** is said over the film, and the stretch she missed is
  shown to her again: after 30 seconds of film, then less and less often
  while it keeps failing. After three in a row the board says what usually
  cures it. The one that used to end an evening is a model loaded with a
  smaller context than Sapphire's **Context Limit** (Settings > LLM).
  Sapphire reads the real size from the server's refusal, sends that turn
  again smaller and carries on.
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
talking, for as long as that board's **Longest question** allows (System >
Devices, 30 seconds unless you changed it). What you said goes to her in the
film's session, with the frames of the last stretch (a glance: nothing of it
is kept in the chat) and the film's lines. If you had paused the film
yourself first, she gets the frame it stands on, whole. The film waits only for your question: it goes on as her turn begins,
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
watch.py                         her part: the beat, the hold on her clock, what she is shown at her turn, a person's turn, what she asks of the player; beside a plain chat: the activity and her clock
app/index.js                     the board in App View, beside a plain chat (the Game Room's app/beside.js gives it the room's ctx)
cast.py                          the film on a board's glass with its sound: the server as the player, her voice mixed in, tap to talk
tools/movie_tools.py             `movie_control`, her tool for the player (hidden; the session's tick brings it)
tools/library_tools.py           `movie_library`: she lists the shelf, searches it, puts a film on (beside the chat, or on a board's glass) and takes it off
shelf.py                         the shelf in words for her: capped lists, a title back into one film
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

Sapphire 2.18.5 or newer (her clock is the Game Room's timer, which asks
this plugin what she sees at her turn; beside a chat, what is said is kept with the film by
core's activities), with the Game Room on. Films on a NAS: the Network
shares plugin, which comes with Sapphire. Nothing is downloaded when it runs: no posters, no
film database, no subtitles from the net.

## What it uses

| What | From | License |
|---|---|---|
| av (PyAV) | PyPI, installed by pip (Settings > Plugins offers it; Sapphire's speech-to-text brings it already) | BSD-3 (PyAV itself). Its PyPI wheels bundle FFmpeg (LGPL-3.0+) linked with x264 and x265 (GPL-2.0+), so the wheel as a whole is GPL. Fetched by pip, never shipped here |
| hls.js 1.7.5, light build (`app/hls.light.min.js`) | shipped in this plugin, unchanged | Apache-2.0 (`app/hls.LICENSE.txt`) |
| Pillow, numpy, psutil, FastAPI | already part of Sapphire | MIT-CMU / BSD-3 (and others, see numpy) / BSD-3 / MIT |

Film files, subtitle files and what speech-to-text makes of a film's sound
are yours and stay on the Sapphire machine. A subtitle file you add for a
film and what was heard of one are kept in the data folder
(`user/game-room/library/movie-night/kept/`): they are not cache. Copies and
the subtitle tracks read out of a file are, and live in Sapphire's cache
folder. This plugin ships no film and fetches none.

## License

This plugin's own code: MIT (`LICENSE`). hls.js keeps its own (table above).
