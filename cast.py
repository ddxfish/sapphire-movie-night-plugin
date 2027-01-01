# cast.py - the film on a board's glass, with its sound (first stage, 2026-12-29).
#
# A satellite with a screen that takes her voice and face as ONE stream
# (core/devices/glass.py av_packet; the board's avatar.h says the packet) can
# show a film the same way: about a second of the film's sound, and the frames
# that fall within it, each a JPEG of the whole picture or of the boxes that
# changed. The board plays the sound and paints each frame when the sound
# reaches its moment, so the two cannot drift.
#
# Here the SERVER is the player: it reads the film (PyAV, as eyes.py does),
# makes the packets at the pace the film plays, and tells watch.py where the
# film is on the same beat a browser board sends. So her turns, her frames and
# her dialogue work exactly as they do with a film in the browser, and what
# she asks of the player (watch.control) is done here.
#
# The board is LENT to the film while it plays (core/devices/glass.py lend):
# what a person says at it lands in the film's session, her turn for it is
# shown the frames of the last stretch as a glance, her face leaves the board
# alone, and this player hears her turn begin and her answer end.
#
# The board's own buttons (s3sat firmware 1.1.0, a board that states `media` and
# `places`): the film goes as a stream of kind "media", which is not her voice
# to the board, and every packet names the glass's seven places (PLACES). The
# film is all that shows until a tap; the tap puts the words up, and a tap on
# one is told to this player (`press`, through glass.lend on_press): skip,
# volume (the board's own speaker), pause and play, leave, and talk.
#
# Talking to her: the middle place. The film pauses and the board's mic is
# asked to listen at once, so ONE tap is "pause and talk". What was said
# becomes her turn (voice.spoken), and the film goes on as her turn begins: it
# waited only for the question. Her answer is laid over the film's sound, the
# film turned down under her, like any line of hers. A pause someone asked for
# stays (her answer is then said by the board itself). A tap and no words: the
# film goes on. The board's wake word or its own button over a film is a
# question too: the board drops the film's sound for it and Sapphire stops the
# stream (`tapped`); the film goes on when her turn for it begins.
# (A board before 1.1.0 has no places: a tap on the middle of the picture is
# its own talk button, which stops the stream; `tapped` pauses and listens.)
#
# Her own lines while the film plays: the film holds the board's speaker, so
# core offers her voice for a lent board to its app first (`sound`). It is
# decoded to the stream's rate and MIXED into the film's sound as the next
# packets are made, the film turned down under her (the gear's "Film volume
# while she speaks"). Paused, the offer is declined and the board says her
# line through its own door.
#
# The film's clock on the board is the board's, not this machine's: it starts
# when the board TAKES the first packet (after a stop it holds new sound off
# for a moment), and it is kept between what the board has taken and the three
# packets it can hold.
#
# When the film is taken off the board, or ends, the board is told (glass.av_end):
# its places go and its glass returns to the page it showed before the film.
#
# Known and not yet dealt with (the README says so too):
#   - a board before 1.1.0 reads any sound on this stream as HER voice, so its
#     wake word takes the film's sound for her speaking, and the film's last
#     picture stays on it until a swipe.
import io
import json
import logging
import re
import struct
import threading
import time

import eyes
import watch

logger = logging.getLogger('movie-night')

SLICE_S = 0.96              # one packet: what the board's player was built around
LEAD_S = 2.0                # packets go this far ahead of the film's clock: the board holds three
FPS = 10                    # whole frames a second the board's panel can paint (firmware/s3sat README: about 10)
JPEG_Q = 70
BEAT_S = 5.0
PACKET_MAX = 480 * 1024     # under glass's own limit (512 KB)
RECTS = 4
LISTEN = ''                 # how long the board's mic listens after a tap: no length said = the board's own longest question (its setting); it ends when the talking stops
HEARD = re.compile(r'^Heard: "(.*)"$', re.S)   # the device door's word for a recording with speech in it
WHO = 'movie-night'         # the name the board is lent under
BURST = 3                   # packets sent before the board has taken one: what it holds
TAKE_WAIT_S = 20            # a board that takes nothing for this long is not showing the film
HELD = 4                    # packets a board has taken and not yet played, at most (three waiting and the one playing)
KEY_S = 10.0                # a whole picture at least this often: a box lost unsaid never lingers longer
RAMP_S = 0.15               # the film's sound goes down under her voice, and back up, over this long
VOICE_MAX_S = 90            # of her voice waiting to be mixed in: more is a mistake
SEEK_S = 30                 # what the board's two skip places move
WAKE_WAIT_S = 20            # the board hears a question by itself (its wake word, its button): the film waits this long for her turn to begin
HEARD_S = 2.0               # ... and this long after the board's hearing is over with no turn begun: nothing was said
END_HOLD_S = 180            # the film ended: the board is still its session's this long (her last words, "what did you think?"), then it is given back
STOP_WAIT_S = 6             # a cast being stopped: its thread tells the board and gives it back within this, or is left to
REFUSED_S = 45              # a board that refuses the film's sound this long (it hears a question, it was just stopped) is not showing it


class _Refused(Exception):
    """The board took none of a stretch's first packets (it is hearing a question, or holds sound off after a stop):
    the same stretch is sent again in a moment. Counted as played, those seconds of film were skipped."""
# The board's seven places and the word on each (Krem, 2026-12-30: skip on the left, volume on the right).
# The bottom one reads "Play" while the film is paused.
PLACES = {'top-left': '+30', 'bottom-left': '-30', 'top-right': 'Vol +', 'bottom-right': 'Vol -',
          'top': 'Leave', 'middle': 'Talk', 'bottom': 'Pause'}

_lock = threading.Lock()
_starting = threading.Lock()
_casts = {}                 # session chat -> _Cast


def _glass():
    from core.devices import glass
    return glass


def boards():
    """[{'id', 'w', 'h', 'fps'}]: the boards a film can be shown on now."""
    out = []
    try:
        g = _glass()
        if getattr(g, 'lend', None) is None:        # a Sapphire before 2.18.4: no board can be lent to a film (start says why)
            return out
        for d, w, h, fps in g.stream_boards(online_only=True):
            try:
                sp = g.av_spec(d)
            except Exception:
                continue
            out.append({'id': d, 'w': sp['w'], 'h': sp['h'], 'fps': sp['fps']})
    except Exception as e:
        logger.info(f"[MOVIE] the boards could not be asked: {e}")
    return out


class _Cast:
    def __init__(self, chat, device, vid, film, t=0.0):
        self.chat, self.device, self.vid, self.film = chat, device, vid, film
        self.place = max(0.0, float(t or 0))        # film seconds: where the board is, as near as the server knows
        self.dur = 0.0
        self.paused = self.ended = self.gone = False
        self.hold = None                            # why it is paused: 'tap' = for a question (it goes on by itself), 'asked' = someone asked for a pause
        self.in_turn = False                        # her turn for this board is running, or her answer is being said there
        self.shown = None                           # the picture as the board has it (what a banner is drawn over)
        self.voice = bytearray()                    # her voice waiting to be mixed into the film's sound (16-bit mono at `rate`)
        self.rate = 16000                           # the stream's sound, as the board plays it (read off the board below)
        self.gain = 1.0                             # the film's own sound, 1 = as it is
        self.lost = 0                               # packets the board never painted whole, as glass counts them
        self.key_at = 0.0
        self.again = threading.Event()              # something changed: the stream starts again from `place`
        self.n = int(time.time() * 1000)
        self.did = 0
        self.beat_at = 0.0
        self.err = ''
        self.run = None                             # the stream going now: {'a0': film time of its first sample, 'wall0': when that plays}
        self.stats = {'packets': 0, 'bytes': 0, 'audio': 0, 'frames': 0, 'keys': 0, 'regions': 0, 'still': 0,
                      'make_ms': 0.0, 'late': 0, 'began': time.time()}
        self.spec = _glass().av_spec(device)
        try:
            from core.devices.voice import wanted
            plays = self.spec.get('plays') or {}
            self.rate = int((wanted(plays) if plays else {}).get('rate') or 16000)
        except Exception:
            pass
        self.media = bool(self.spec.get('media'))   # the board knows a film from her voice (kind "media"), and can be told it is over
        self.named = bool(self.spec.get('places'))  # ... and shows the words of its places at a tap
        self.her_now = False                        # the packet being made has a line of hers in its sound
        self.turns = 0                              # her turns begun for this board
        self.asking = None                          # a question is being heard: 'mic' = this player asked the board's mic to listen, 'wake' = the board hears it by itself
        self.pid = 0                                # every pause has a number: whatever lets the film go on again says which pause it means
        self.moved = False                          # `place` was just set by hand (a skip): it stands until the stream starts from it
        self.closing = False                        # the film's last packet is made: nothing more can be mixed into its sound
        self.told_over = False                      # the board has been told this film is over
        self.ended_at = 0.0
        self.dirty = False                          # something was asked: the player's thread drops what the board holds before it goes on
        self.refused_at = None                      # since when the board has refused the film's sound
        self.quiet = threading.Event()              # ... and it has: the board holds nothing of the film's
        self.quiet.set()
        # as the person who put the film on: the session's film is theirs (watch._key), and this thread says where it is
        from core import acting
        self.thread = acting.spawn(self._run, name=f'movie-cast-{device}')

    # ── what is asked of it (any thread) ──
    def do(self, cmd):
        """One thing asked of the player (watch.control's `cmd`). True when done."""
        if self.gone:
            return False                            # a cast on its way out does nothing more (a new one may have the board)
        n, action = int(cmd.get('n') or 0), cmd.get('action')
        later = same = False
        with _lock:
            if n and n <= self.did:
                return True
            self.did = max(self.did, n)
            if action == 'play':
                self.err = ''
                if self.ended:
                    self.place, self.ended, self.paused, self.hold = 0.0, False, False, None
                elif not self.paused:
                    same = True                     # it plays: nothing to start again
                elif self.in_turn or self.asking:   # play while she answers at the board itself, or while a question is being heard: when that is over
                    self.hold = 'tap'
                    later = True
                else:
                    self.paused, self.hold = False, None
            elif action == 'pause':
                if not self.paused:
                    self.place = self.now_at()
                    self.pid += 1
                self.paused, self.hold = True, 'asked'      # (a pause for a question becomes one that stays)
            elif action == 'seek':
                self.place, self.ended, self.moved = max(0.0, float(cmd.get('t') or 0)), False, True
            elif action == 'volume':
                pass
            else:
                return False
        if action == 'volume':
            try:
                from core.devices import engine
                engine.run(self.device, 'speaker', 'volume', str(int(cmd.get('level') or 0)), owner=True)
            except Exception as e:
                logger.info(f"[MOVIE] {self.device}: its volume was not set ({e})")
            self._beat(force=True)                  # said at once, as the rest is: her tool is waiting to hear it was done
            return True
        if not later and not same:
            if action == 'pause':
                with _lock:
                    self.voice.clear()              # a line of hers half said is not finished minutes later
            self._changed()
        self._beat(force=True)                      # said at once: her tool is waiting to hear it was done
        return True

    def _changed(self):
        """Something was asked (any thread). The player's own thread drops what the board holds and then
        starts again from `place`, or rests: only that thread sends the board anything of the film's, so
        nothing of the old stretch can land after the clear (a second of film played on after a pause, and
        a late packet put a finished film back on the glass, scouts 2026-12-30)."""
        self.quiet.clear()
        self.dirty = True
        self.again.set()

    def places(self):
        """The word on each of the board's places, as the film is now."""
        return dict(PLACES, bottom='Play' if (self.paused or self.ended) else 'Pause')

    def press(self, place, how='short'):
        """A tap on one of the board's places (glass.lend on_press): the person's own hand on the player."""
        if self.gone:
            return
        logger.info(f"[MOVIE] {self.device}: {place} tapped ({self.places().get(place, '?')})")
        if place == 'middle':
            self._ask()
        elif place == 'top':
            stop(self.chat)
        elif place in ('top-right', 'bottom-right'):
            try:
                from core.devices import engine
                engine.run(self.device, 'speaker', 'volume', 'up' if place == 'top-right' else 'down', owner=True)
            except Exception as e:
                logger.info(f"[MOVIE] {self.device}: its volume was not stepped ({e})")
        elif place == 'bottom':
            watch.control(self.chat, 'play' if (self.paused or self.ended) else 'pause', wait=0, by='person')
        elif place in ('top-left', 'bottom-left'):
            watch.control(self.chat, 'seek', to=f"{'+' if place == 'top-left' else '-'}{SEEK_S}", wait=0, by='person')

    def _ask(self):
        """Pause and listen: a question is about to be asked at the board."""
        with _lock:
            if self.gone or self.asking:
                return False
            self.asking = 'mic'
            if not self.paused:
                self.place, self.paused, self.hold = self.now_at(), True, 'tap'
                self.pid += 1
            pid = self.pid
            self.voice.clear()                      # what was left of a line of hers goes too
        logger.info(f"[MOVIE] {self.device}: a question at the board: paused at {eyes.clock(self.place)}, listening")
        self._changed()
        try:
            from core import acting
            acting.spawn(self._listen, args=(pid,), name=f'movie-cast-listen-{self.device}').start()
        except Exception:
            self.asking = None
            raise
        return True

    def _hearing(self):
        """The board is hearing a question by itself right now (its wake word, its button), as core's wake desk knows it."""
        try:
            from core.devices import wake
            return bool(wake.holds(self.device))
        except Exception:
            return False

    def tapped(self):
        """Core cleared the stream to this board (glass.lend on_stop): she was stopped there, or a
        question is being asked over the film. Three cases:
          - the board hears a question by itself (its wake word, its button: core's wake desk holds a
            hearing for it): the film pauses and goes on when her turn for it begins;
          - a stop of HER on a board that knows a film (her stop tool, "stop" said in a room): what
            was left of a line of hers goes, and the film plays on from where the board is;
          - a board before 1.1.0, whose stop is the tap on the middle of its picture: pause, and its
            mic is asked to listen."""
        question = self._hearing()
        with _lock:
            if self.paused or self.gone:
                return False                        # a stop while it is paused (the tap that starts a question): nothing of ours was going
            self.voice.clear()                      # she was stopped: what was left of her line goes too
            self.place = self.now_at()
            if not question and self.media:
                self.moved = True                   # the board dropped what it held: the film starts again from where it was
                how = None
            else:
                self.paused, self.hold = True, 'tap'
                self.pid += 1
                how = self.asking = 'wake' if question else 'mic'
            pid, turns = self.pid, self.turns
        logger.info(f"[MOVIE] {self.device}: stopped from the board's side at {eyes.clock(self.place)}: "
                    f"{ {'wake': 'paused, waiting for the question', 'mic': 'paused, listening'}.get(how, 'her line dropped, the film plays on') }")
        self._changed()
        from core import acting
        if how == 'wake':
            acting.spawn(self._await_turn, args=(pid, turns), name=f'movie-cast-wait-{self.device}').start()
        elif how == 'mic':
            acting.spawn(self._listen, args=(pid,), name=f'movie-cast-listen-{self.device}').start()
        return True

    def _await_turn(self, pid, turns):
        """The board hears a question by itself: her turn for it begins soon (the film goes on with it, `turn`),
        or nothing was said and the film goes on."""
        end, over = time.monotonic() + WAKE_WAIT_S, None
        while time.monotonic() < end and not self.gone:
            if self.turns != turns:
                return                              # her turn began, and the film went on with it
            if self._hearing():
                over = None
            else:                                   # the board's hearing is over: its turn begins within a moment, or there was no question
                over = over or time.monotonic()
                if time.monotonic() - over > HEARD_S:
                    break
            time.sleep(0.25)
        with _lock:
            if self.asking == 'wake' and self.pid == pid:
                self.asking = None
        self._go_on(pid)

    def _listen(self, pid):
        """A question is about to be asked: the board's mic listens now."""
        try:
            self._hear(pid)
        finally:
            with _lock:
                if self.asking == 'mic':
                    self.asking = None

    def _hear(self, pid):
        self.quiet.wait(3)                          # the board has dropped the film's sound: the mic hears the room
        self._banner('listening...')
        try:
            from core.devices import engine
            said, ok = engine.run(self.device, 'mic', 'listen', LISTEN, owner=True)
        except Exception as e:
            said, ok = str(e), False
        heard = HEARD.match(str(said or '').strip()) if ok else None
        words = heard.group(1).strip() if heard else ''
        with _lock:
            self.asking = None                      # the listening is over: the question's own turn may let the film go on
        if self.gone:
            return
        if words:
            self._banner('...')
            try:
                from core.devices import voice
                out = voice.spoken(self.device, words)
            except Exception as e:
                out = {'ok': False, 'error': str(e)}
            if out.get('accepted'):
                return                              # her turn begins: turn('start') lets the film go on
            logger.info(f"[MOVIE] {self.device}: what was said there started no turn ({out.get('error') or 'not taken'})")
        elif not ok:
            logger.info(f"[MOVIE] {self.device}: the board could not listen ({str(said)[:120]})")
        self._go_on(pid)

    def turn(self, phase):
        """Core's word on her turn for this board (glass.lend on_turn): it begins, or her answer has been said."""
        if phase == 'start':
            # The film waited only for the question (Krem, 2026-12-30): it goes on while she thinks, and her
            # answer is laid over its sound like any line of hers (`sound`). A pause someone asked for stays.
            with _lock:
                self.in_turn = True
                self.turns += 1
                if self.asking == 'wake':
                    self.asking = None              # the question the board heard by itself has become this turn
                go = self.paused and self.hold == 'tap' and not self.gone and not self.asking   # (another question still being heard: not yet)
                if go:
                    self.paused, self.hold = False, None
            if go:
                self._changed()
                self._beat(force=True)              # told at once: "pause it" must not be answered "it is paused" (scouts 2026-12-30)
            return
        with _lock:
            self.in_turn = False
        self._go_on()

    def _go_on(self, pid=None):
        """The film goes on by itself after a question, unless someone asked for a pause meanwhile. `pid`:
        the pause the caller means; a newer pause is not its to end. Never while a question is being heard
        (the film resumed in the middle of a second question asked over her answer, scouts 2026-12-30)."""
        with _lock:
            if self.hold != 'tap' or self.gone or self.in_turn or self.asking or (pid is not None and pid != self.pid):
                return
            self.paused, self.hold = False, None
        self._changed()
        self._beat(force=True)

    def glance(self):
        """What she is shown with a question asked at the board: the frames of the last stretch. Over a film
        someone PAUSED (not the pause a question makes by itself): the frame it stands on, whole."""
        still = self.still()
        return watch.look(self.chat) if still is None else watch.look(self.chat, still=still)

    def still(self):
        """Film seconds the picture stands on when someone PAUSED the film; None while it plays, at its end,
        and in the pause a question makes by itself."""
        with _lock:
            return self.place if self.paused and self.hold == 'asked' and not self.ended and not self.gone else None

    def _banner(self, words):
        """A word across the foot of the frozen picture (a packet with no sound: the speaker stays free)."""
        if self.gone:
            return
        try:
            import numpy as np
            from PIL import Image, ImageDraw, ImageFont
            bw, bh = self.spec['w'], self.spec['h']
            img = Image.fromarray(self.shown) if self.shown is not None else Image.new('RGB', (bw, bh))
            draw = ImageDraw.Draw(img)
            try:
                font = ImageFont.load_default(size=18)
            except TypeError:                       # an older Pillow: its one small font
                font = ImageFont.load_default()
            draw.rectangle([0, bh - 34, bw, bh], fill=(0, 0, 0))
            box = draw.textbbox((0, 0), words, font=font)
            draw.text(((bw - (box[2] - box[0])) // 2, bh - 28), words, fill=(235, 235, 235), font=font)
            b = io.BytesIO()
            img.save(b, 'JPEG', quality=JPEG_Q)
            entry = ({'t': 0, 'x': 0, 'y': 0, 'w': bw, 'h': bh, 'key': True}, b.getvalue())
            said = {'sr': 16000, 'codec': 'pcm', 'samples': 0, 'block': 0}
            _glass().av_packet(self.device, self._pack(b'', said, 400, [entry], kind='idle'), voice=False)
            self.shown = np.asarray(img)
        except Exception as e:
            logger.info(f"[MOVIE] {self.device}: no word over the picture ({e})")

    def _tell_places(self):
        """The places' words as they are now, with no picture and no sound (the bottom one reads "Play" once paused)."""
        if not self.named or self.gone:
            return
        try:
            said = {'sr': 16000, 'codec': 'pcm', 'samples': 0, 'block': 0}
            _glass().av_packet(self.device, self._pack(b'', said, 100, [], kind='idle'), voice=False)
        except Exception as e:
            logger.info(f"[MOVIE] {self.device}: its places were not told ({e})")

    def stop(self):
        """The film leaves the board. The player's own thread tells the board and gives it back, once it
        has sent its last packet: told from here, a packet still on its way put the film back."""
        with _lock:
            if not self.gone:
                self.place = self.now_at()
            self.gone = True
        self.again.set()

    def _leave(self, why):
        """The film leaves the board by itself (from the player's own thread)."""
        logger.info(f"[MOVIE] {self.device}: {why}: the film leaves the board")
        with _lock:
            self.gone = True
            if _casts.get(self.chat) is self:
                _casts.pop(self.chat, None)
        watch.take(self.chat, None)

    def _over(self):
        """The board is told the film is over: its places go, its own page comes back (a board before 1.1.0 is only cleared)."""
        self.told_over = True
        end = getattr(_glass(), 'av_end', None)
        if not (self.media and end is not None and end(self.device)):
            self._silence()

    def now_at(self):
        """Where the film is on the board now (under _lock or not: a few numbers).
        The board's clock: from when it took this stream's first packet, and never
        outside what it has taken and can still be holding."""
        run = self.run
        if not run or self.paused or self.ended or self.moved:
            return self.place
        if run['wall0'] is None:
            return run['a0']                        # sent, and the board has not taken it yet
        at = time.monotonic() - run['wall0']
        took = run['took'] * SLICE_S
        at = max(took - HELD * SLICE_S, min(at, took))
        return min(run['a0'] + max(0.0, at), self.dur or 1e9)

    def _taken(self):
        """How many of this stream's packets the board has taken; its clock starts at the first."""
        run = self.run
        if not run or run['sent0'] is None:
            return 0
        try:
            st = _glass().av_status(self.device) or {}
        except Exception:
            st = {}
        sent = self._count(st)
        took = sent - run['sent0'] if sent >= run['sent0'] else sent     # a sender made anew counts from nothing
        run['took'] = max(run['took'], took)
        if run['took'] and run['wall0'] is None:
            run['wall0'] = time.monotonic()
            self.refused_at = None
        return run['took']

    def _refused(self, run):
        """The board answered every packet of this stretch so far and took none (glass counts what it took)."""
        try:
            st = _glass().av_status(self.device) or {}
        except Exception:
            return False
        return 'taken' in st and not st.get('queued') and int(st.get('taken') or 0) <= int(run['sent0'] or 0)

    @staticmethod
    def _count(st):
        """Packets the board TOOK, as glass's sender counts them (one it refused while it heard a question
        is sent and not taken; a core before 2.18.4's last build counts only sent)."""
        st = st or {}
        return int(st.get('taken', st.get('sent')) or 0)

    def sound(self, audio, kind):
        """Her voice for this board, offered by core (glass.lend sound): taken while the film
        plays (it is mixed into the film's sound; the seconds taken are answered), declined
        while it is paused: the board's own door says it then."""
        with _lock:
            if self.paused or self.ended or self.gone or self.closing:      # (a stream just starting takes it: it is mixed into its first packets)
                return 0
            rate = self.rate
        import av
        pcm = bytearray()
        with av.open(io.BytesIO(bytes(audio))) as c:
            fit = av.AudioResampler(format='s16', layout='mono', rate=rate)
            for frame in c.decode(audio=0):
                for piece in fit.resample(frame) or []:
                    pcm.extend(bytes(piece.planes[0])[:piece.samples * 2])
            for piece in fit.resample(None) or []:
                pcm.extend(bytes(piece.planes[0])[:piece.samples * 2])
        if not pcm:
            return 0
        with _lock:
            if self.paused or self.gone:
                return 0
            if len(self.voice) > VOICE_MAX_S * rate * 2:
                return 0
            self.voice.extend(pcm)
        logger.info(f"[MOVIE] {self.device}: {len(pcm) / 2 / rate:.1f} s of her voice goes into the film's sound")
        return len(pcm) / 2 / rate

    def _mix(self, chunk, n):
        """One packet's worth of the film's sound with what waits of her voice laid over it,
        the film turned down under her and brought back after."""
        with _lock:
            hers = bytes(self.voice[:n * 2])
            del self.voice[:n * 2]
        self.her_now = bool(hers)
        if not hers and self.gain == 1.0:
            return chunk
        import numpy as np
        film = np.frombuffer(chunk, dtype='<i2').astype(np.float32)
        want = max(0.0, min(1.0, float(watch._cfg().get('duck', 30)) / 100)) if hers else 1.0
        gain = np.full(len(film), want, dtype=np.float32)
        ramp = min(len(film), int(self.rate * RAMP_S))
        gain[:ramp] = np.linspace(self.gain, want, ramp, dtype=np.float32)
        self.gain = want
        out = film * gain
        if hers:
            v = np.frombuffer(hers, dtype='<i2').astype(np.float32)
            out[:len(v)] += v
        return np.clip(out, -32768, 32767).astype('<i2').tobytes()

    def _silence(self):
        try:
            _glass().av_clear(self.device, upstream=False)
        except Exception as e:
            logger.info(f"[MOVIE] {self.device}: its stream was not cleared ({e})")

    # ── the player's own thread ──
    def _run(self):
        g = _glass()
        watch.hand(self.chat, self.do)
        try:
            while not self.gone:
                self.again.clear()
                if self.dirty:                      # something was asked: the board drops what it holds, from this thread and no other
                    self.dirty = False
                    self._silence()
                    self.quiet.set()
                if self.gone:
                    break
                if self.paused or self.ended:
                    if self.ended and not self.in_turn and time.monotonic() - self.ended_at > END_HOLD_S:
                        self._leave('it ended a while ago')     # the board is its own again: what is said there lands where it always did
                        break
                    if not self.ended:
                        self._tell_places()         # every few seconds while it rests: a board forgets places nobody names (their sender may be gone)
                    self._beat(force=True)
                    self.again.wait(BEAT_S)
                    continue
                try:
                    try:
                        self._stream()
                    except _Refused:
                        now = time.monotonic()
                        self.refused_at = self.refused_at or now
                        if now - self.refused_at > REFUSED_S:
                            raise RuntimeError('the board is not taking the film')
                        self.run = None
                        self.again.wait(0.5)        # the same stretch again in a moment: nothing of the film is skipped
                        continue
                except Exception as e:
                    self.err = f'{type(e).__name__}: {e}'[:200]
                    logger.warning(f"[MOVIE] {self.device}: the film stopped on the board: {self.err}")
                    with _lock:
                        self.place, self.paused, self.hold = self.now_at(), True, None
                        self.pid += 1
                self.run = None
        finally:
            self.quiet.set()
            watch.hand(self.chat, None, was=self.do)
            try:
                if (g.lent(self.device) or {}).get('on_turn') == self.turn:    # still lent to THIS film (a new one may have taken the board over:
                    if not self.told_over:                                     # then nothing of ours is said to it, or its film would end)
                        self._over()
                    g.give_back(self.device, who=WHO)
            except Exception:
                pass
            with _lock:
                if _casts.get(self.chat) is self:
                    _casts.pop(self.chat, None)
            s = self.stats
            logger.info(f"[MOVIE] {self.device}: cast over: {s['packets']} packets, {s['bytes'] // 1024} KB "
                        f"({s['audio'] // 1024} sound), {s['frames']} frames ({s['keys']} whole, {s['regions']} boxes), {s['late']} late")

    def _beat(self, force=False):
        if self.gone:
            return                                  # the film has left: a late word would take it back from the browser
        now = time.monotonic()
        with _lock:                                 # several threads say where the film is: one number, one picture of it, each
            if not force and now - self.beat_at < BEAT_S:
                return
            self.beat_at = now
            self.n += 1
            body = {'id': self.vid, 't': self.now_at(), 'dur': self.dur, 'paused': self.paused, 'ended': self.ended,
                    'board': 'glass:' + self.device, 'n': self.n, 'did': self.did}
        if not force:
            try:
                if watch._private(self.chat).get('private_chat'):     # made private since it went on the board: its picture and sound cross the WiFi in the clear
                    self._leave('its session is private now')
                    self.again.set()
                    return
            except Exception:
                pass
        try:
            out = watch.beat(self.chat, body)
            for c in (out.get('do') or []) if isinstance(out, dict) else []:
                self.do(c)
        except Exception as e:
            logger.info(f"[MOVIE] {self.device}: a beat was not taken ({e})")

    def _picture(self, frame, last):
        """[(entry, jpeg)] for one film frame at this board's box, and the picture as the board then has it."""
        import numpy as np
        from PIL import Image
        from core import avatar_diff
        bw, bh = self.spec['w'], self.spec['h']
        k = min(bw / frame.width, bh / frame.height)
        pw, ph = max(2, int(frame.width * k) // 2 * 2), max(2, int(frame.height * k) // 2 * 2)
        img = np.zeros((bh, bw, 3), dtype=np.uint8)
        x0, y0 = (bw - pw) // 2, (bh - ph) // 2
        img[y0:y0 + ph, x0:x0 + pw] = frame.reformat(width=pw, height=ph, format='rgb24').to_ndarray()

        def jpeg(arr):
            b = io.BytesIO()
            Image.fromarray(arr).save(b, 'JPEG', quality=JPEG_Q)
            return b.getvalue()
        boxes = 'key' if last is None or last.shape != img.shape else avatar_diff.plan(last, img, RECTS)
        if boxes == 'still':
            self.stats['still'] += 1
            return [], last
        if boxes == 'key':
            self.stats['keys'] += 1
            self.key_at = time.monotonic()
            return [({'x': 0, 'y': 0, 'w': bw, 'h': bh, 'key': True}, jpeg(img))], img
        out = []
        for x, y, w, h in boxes:
            last[y:y + h, x:x + w] = img[y:y + h, x:x + w]
            out.append(({'x': x, 'y': y, 'w': w, 'h': h, 'key': False}, jpeg(img[y:y + h, x:x + w])))
        self.stats['regions'] += len(out)
        return out, last

    def _pack(self, audio, said, ms, entries, kind='speech', her=False):
        """The packet as the board reads it (avatar.h v2; v1 for a board that states no v2). The film's own
        packets are kind "media" on a board that knows one (`her`: a line of hers is in the sound)."""
        frames = [e for e, _ in entries]
        bodies = b''.join(b for _, b in entries)
        if kind == 'speech' and self.media:
            kind = 'media'
        if self.spec['v'] >= 2:
            meta = {'v': 2, 'kind': kind, 'sr': said['sr'], 'codec': said['codec'], 'audio': len(audio),
                    'samples': said['samples'], 'block': said['block'], 'ms': ms, 'nf': len(frames)}
            table = b''.join(struct.pack('>HHHHHHI', max(0, min(65535, f['t'])), f['x'], f['y'], f['w'], f['h'],
                                         1 if f['key'] else 0, len(b)) for f, b in entries)
            tail = table + audio
        else:
            meta = {'kind': kind, 'sr': said['sr'], 'audio': len(audio), 'ms': ms,
                    'frames': [dict(f, n=len(b)) for f, b in entries]}
            if said['codec'] != 'pcm':
                meta.update(codec=said['codec'], samples=said['samples'], block=said['block'])
            tail = audio
        if her and kind == 'media':
            meta['her'] = True
        if self.named:
            meta['places'] = self.places()
        meta = json.dumps(meta).encode()
        if (4 + len(meta)) % 4:
            meta += b' ' * (4 - (4 + len(meta)) % 4)
        return struct.pack('>I', len(meta)) + meta + tail + bodies

    def _stream(self):
        """Play from `place` until the film ends or something is asked."""
        import av
        from core.devices.voice import StreamFit, fit_pcm, wanted
        g = _glass()
        plays = self.spec.get('plays') or {}
        want = wanted(plays) if plays else None
        rate = int((want or {}).get('rate') or 16000)
        n = int(rate * SLICE_S)                       # samples a packet: the film's clock on the board
        with _lock:
            self.rate, self.gain = rate, 1.0
        fps = max(1, min(FPS, int(self.spec.get('fps') or FPS)))
        limit = max(1, int(self.spec.get('frames') or 32))
        fit = StreamFit()
        self.moved = self.closing = self.told_over = False
        start = self.place
        with eyes.opened(self.film['src']) as c:
            vs = next((s for s in c.streams if s.type == 'video'), None)
            if vs is None:
                raise RuntimeError('this file has no picture')
            tracks = [s for s in c.streams if s.type == 'audio']
            au = min(tracks, key=lambda x: eyes.audio_rank(str(getattr(x, 'language', None) or '').lower(), eyes._flags(x),
                                                           (x.metadata or {}).get('title'), int(x.index))) if tracks else None
            zero = eyes._zero(c)
            if c.duration:
                self.dur = max(self.dur, float(c.duration) / av.time_base)
            try:
                c.seek(max(0, int((start + zero - 0.5) * av.time_base)), backward=True, any_frame=False)
            except Exception:
                pass
            resample = av.AudioResampler(format='s16', layout='mono', rate=rate)
            pcm = bytearray()                         # the film's sound from a0 on, what no packet has taken yet
            a0 = None                                 # film time of the first sample
            pics = []                                 # (film time, frame) not yet in a packet
            vtop = start
            k, last, step, take_at = 0, None, 1.0 / fps, start
            self.run = None

            def emit(final=False):
                """Packets whose sound is whole and whose pictures have been read."""
                nonlocal k, last, pcm
                while not self.again.is_set():
                    lo = (a0 if a0 is not None else start) + k * SLICE_S
                    hi = lo + SLICE_S
                    have = len(pcm) >= n * 2
                    if not final and not (have and (vtop >= hi or len(pcm) >= n * 2 * 4)):
                        return
                    if final and not pcm and not pics:
                        return
                    began = time.perf_counter()
                    chunk = bytes(pcm[:n * 2]).ljust(n * 2, b'\0') if (have or final) else b''
                    del pcm[:n * 2]
                    audio, said = fit_pcm(self._mix(chunk, n), rate, plays, fit)
                    entries = []
                    try:
                        lost = int(g.av_lost(self.device))
                    except Exception:
                        lost = self.lost
                    if lost != self.lost or time.monotonic() - self.key_at > KEY_S:
                        self.lost, last = lost, None  # the board may not have what was sent (or it is time): a whole picture
                    cut = False
                    while pics and pics[0][0] < hi:
                        at, frame = pics.pop(0)
                        made, last = self._picture(frame, last)
                        t_ms = max(0, min(int(SLICE_S * 1000) - 1, int((at - lo) * 1000)))
                        self.shown = last
                        for e, body in made:
                            if len(entries) < limit:
                                entries.append((dict(e, t=t_ms), body))
                            else:
                                cut = True
                        self.stats['frames'] += 1
                    if cut:
                        last = None                   # more boxes than the board takes in a packet: what it has is not what was made, so a whole picture next
                    her = self.her_now
                    packet = self._pack(audio, said, int(SLICE_S * 1000), entries, her=her)
                    if len(packet) > PACKET_MAX:      # a second of film too heavy for the board: its sound alone, the next whole picture soon
                        packet, last = self._pack(audio, said, int(SLICE_S * 1000), [], her=her), None
                    self.stats['make_ms'] += (time.perf_counter() - began) * 1000
                    if self.run is None:
                        self.run = {'a0': lo, 'wall0': None, 'sent0': None, 'took': 0}
                    run, asked = self.run, time.monotonic()
                    # The board's clock paces the film. Until it has taken a packet (after a stop it holds
                    # new sound off for a moment) only what it can hold is sent; then each one LEAD_S ahead.
                    while not self.again.is_set():
                        self._taken()
                        if run['wall0'] is None:
                            if k < BURST:
                                break
                            if time.monotonic() - asked > TAKE_WAIT_S:
                                raise RuntimeError('the board is not taking the film')
                            if time.monotonic() - asked > 1.0 and self._refused(run):
                                raise _Refused()
                            wait = 0.1
                        else:
                            wait = run['wall0'] + k * SLICE_S - LEAD_S - time.monotonic()
                            if wait <= 0:
                                if wait < -1.0:
                                    self.stats['late'] += 1
                                break
                        self.again.wait(min(wait, 0.25))
                        self._beat()
                    if self.again.is_set():
                        return
                    st = g.av_packet(self.device, packet, voice=True)
                    if run['sent0'] is None:
                        run['sent0'] = self._count(st)
                    self.stats['packets'] += 1
                    self.stats['bytes'] += len(packet)
                    self.stats['audio'] += len(audio)
                    k += 1
                    self._beat()
                    if final and not pcm and not pics:
                        return

            streams = [vs] + ([au] if au is not None else [])
            for packet in c.demux(*streams):
                if self.again.is_set():
                    return
                for frame in packet.decode():
                    if frame.pts is None:
                        continue
                    at = float(frame.pts * packet.stream.time_base) - zero
                    if packet.stream is vs:
                        vtop = max(vtop, at)
                        if at < start:
                            continue
                        if at - take_at > 1.0:
                            take_at = at              # a hole in the film's times: from here
                        if at >= take_at - 0.004:
                            pics.append((at, frame))
                            take_at += step
                        if au is None:                # no sound in this film: silence is its clock
                            if a0 is None:
                                a0 = at
                            need = int((at - a0) * rate) * 2 - (k * n * 2 + len(pcm))
                            if need > 0:
                                pcm.extend(b'\0' * need)
                    else:
                        if at + frame.samples / float(frame.sample_rate or rate) <= start:
                            continue
                        made = resample.resample(frame)
                        for piece in (made if isinstance(made, list) else [made]):
                            if piece is None or not piece.samples:
                                continue
                            if a0 is None:
                                a0 = at
                            pcm.extend(bytes(piece.planes[0])[:piece.samples * 2])
                emit()
            emit(final=True)
        if not self.again.is_set():
            self.closing = True                       # no packet is left to carry a line of hers: the board's own door says what comes now
            run = self.run
            end = (run['wall0'] or time.monotonic()) + k * SLICE_S if run else time.monotonic()
            while time.monotonic() < end and not self.again.is_set():      # what the board still holds plays out
                self.again.wait(0.25)
                self._taken()
                self._beat()
            if not self.again.is_set():
                with _lock:
                    self.place, self.ended, self.ended_at = self.dur or self.now_at(), True, time.monotonic()
                self._over()                          # the board's own page is back; the film is this session's for END_HOLD_S more: her last words are said there


def start(chat, device, vid, film, t=0.0):
    """Show this film on that board for this session, from `t`. The _Cast."""
    device = str(device or '').strip().lower()
    lend = getattr(_glass(), 'lend', None)
    if lend is None:
        # Without the lease her own face stream and the film would both feed the board, and what is said
        # at it would land in the board's chat, not the film's.
        raise RuntimeError('Showing a film on a board needs Sapphire 2.18.4 or newer.')
    with _starting:                                     # one start at a time: two at once each passed the check and both fed the board
        with _lock:
            for other in _casts.values():
                if other.device == device and other.chat != chat and not other.gone:
                    raise RuntimeError('that board is showing a film for another session')
        stop(chat)
        cast = _Cast(chat, device, vid, film, t)        # LookupError: a board that takes no such stream
        try:                                            # RuntimeError: another app has the board. From here what is said at it lands in this session.
            lend(device, WHO, chat=chat, glance=cast.glance, on_turn=cast.turn, sound=cast.sound,
                 on_press=cast.press, places=PLACES if cast.named else None, on_stop=cast.tapped)
        except TypeError:
            raise RuntimeError('Showing a film on a board needs Sapphire 2.18.4 or newer.')
        watch.take(chat, 'glass:' + device)             # the film is this board's now: the browser's beats do not hold it
        with _lock:
            _casts[chat] = cast
        cast.thread.start()
    logger.info(f"[MOVIE] {watch._label(chat)}: {film['title']} on {device} from {eyes.clock(cast.place)} "
                f"({cast.spec['w']}x{cast.spec['h']}, packet v{cast.spec['v']})")
    return cast


def stop(chat):
    """The film leaves the board. Where it was (film seconds), or None when none was on."""
    with _lock:
        cast = _casts.pop(chat, None)
    if not cast:
        return None
    cast.stop()
    watch.take(chat, None)                              # the next board to say where the film is has it
    if cast.thread is not threading.current_thread() and cast.thread.is_alive():
        cast.thread.join(STOP_WAIT_S)                   # it has told the board and given it back: the next film there starts clean
    return cast.place


def stop_all():
    """Every film leaves its board (the plugin is unloaded or reloaded: a player left running could not be stopped from the page)."""
    with _lock:
        chats = list(_casts)
    for chat in chats:
        try:
            stop(chat)
        except Exception as e:
            logger.info(f"[MOVIE] a film was not taken off its board ({e})")


def still(chat):
    """Where this session's film stands paused on a board (film seconds), or None: no film on a board, or not
    paused by someone. A line TYPED in the room while the film is on a board asks about that frame too."""
    with _lock:
        cast = _casts.get(chat)
    return cast.still() if cast else None


def status(chat):
    with _lock:
        cast = _casts.get(chat)
    if not cast:
        return None
    s = dict(cast.stats)
    secs = max(1.0, time.time() - s.pop('began'))
    try:
        board = _glass().av_status(cast.device)
    except Exception:
        board = None
    return {'device': cast.device, 'id': cast.vid, 'film': cast.film['title'], 't': round(cast.now_at(), 1), 'dur': round(cast.dur, 1),
            'paused': cast.paused, 'ended': cast.ended, 'error': cast.err, 'box': [cast.spec['w'], cast.spec['h']],
            'kbps': round(s['bytes'] * 8 / secs / 1000), 'make_ms_a_packet': round(s['make_ms'] / max(1, s['packets']), 1),
            'sent': s, 'board': board}
