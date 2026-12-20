"""Max, the Reachy Mini personal assistant.  Run with ./run_max.sh"""
from __future__ import annotations

import math
import random
import re
import sys
import threading
import time

import numpy as np

from reachy_mini import ReachyMini

from . import config
from .body import Body, chirp, droid_chatter
from .brain import Brain
from .ears import Ears, MicStalled
from .voice import Voice
from . import reminders
from . import hermes_link
from .naptime import parse_nap, say_length

WAKE_RE = re.compile(r"\b(" + "|".join(re.escape(w) for w in config.WAKE_WORDS) + r")\b", re.I)
PHANTOMS = {"", "you", "thank you", "thank you.", "thanks for watching!", "bye.", ".", "hey max."}
SLEEP_RE = re.compile(r"\b(go to sleep|goodnight|good night|sleep now)\b", re.I)
LEARN_FACE_RE = re.compile(r"\b(learn|remember|memorize|save|scan)\s+(my|this|her|his|the|our)?\s*face\b", re.I)
FORGET_FACE_RE = re.compile(r"\bforget\s+(my|this|her|his|([a-z]+)'s)\s+face\b", re.I)
LEARN_VOICE_RE = re.compile(r"\b(learn|remember|memorize|save|know)\s+(my|this|her|his|the|our)?\s*voice\b", re.I)
FORGET_VOICE_RE = re.compile(r"\bforget\s+(my|this|her|his|([a-z]+)'s)\s+voice\b", re.I)
SING_RE = re.compile(r"\bsing\b|\bplay (me )?(a |some |your |that )?(song|tune|music)\b", re.I)
NEW_PERSON_RE = re.compile(r"\b(learn|meet|remember)\s+(a\s+|some)?(new|someone|somebody)\b|\bnew (voice|person)\b", re.I)
FACE_NAME_RE = re.compile(r"\b(?:i am|i'm|this is|it's|her name is|his name is|my name is|name is|for)\s+([a-z]+)", re.I)
FORGET_RE = re.compile(r"\b(forget (everything|our conversation)|start over|new conversation)\b", re.I)


def find_wake_word(text: str) -> tuple[bool, str]:
    """Return (heard_name, text_without_greeting)."""
    words = text.split()
    head = " ".join(words[: config.WAKE_WORD_WINDOW])
    m = WAKE_RE.search(head)
    if not m:
        return False, text
    rest = text[m.end():] if m.start() <= len("hey okay hi hello ") else text
    rest = rest.lstrip(" ,.!?-")
    return True, rest


def check_robot_speaker() -> None:
    """Make sure audio goes to Max's own speaker, never the Mac's."""
    import gi
    gi.require_version("Gst", "1.0")
    from gi.repository import Gst
    from reachy_mini.media.device_detection import get_audio_device

    Gst.init(None)
    sink = get_audio_device("Sink") or ""
    if "Reachy Mini Audio" not in sink:
        sys.exit("✗ Max's speaker (Reachy Mini Audio) was not found. Is the USB cable plugged in? "
                 "Refusing to play through the Mac's speakers.")
    print("✓ Audio output: Max's own speaker")


class Max:
    """The whole robot: hears, decides, thinks, speaks, moves, sees and remembers. One main loop in run()."""
    def __init__(self, mini: ReachyMini):
        self.mini = mini
        self.media = mini.media
        if self.media.audio is None:
            sys.exit("✗ Robot audio isn't available (is the daemon running with media?).")
        print("Loading voice…");  self.voice = Voice(config.VOICE_PRESET, out_sr=self.media.get_output_audio_samplerate())
        self.media.start_recording()
        self.media.start_playing()
        print("Loading ears…");   self.ears = Ears(self.media)
        try:
            from .memory import get_memory
            mem = get_memory()
            new = mem.sync_profile() + (mem.import_hermes() if config.HERMES_ENABLED else 0)
            mem.reindex()
            mem.load_knowledge()      # quick when nothing changed; picks up edited packs and restored backups
            if config.LOG_CONVERSATIONS:
                mem.prune_conversations(config.CONVERSATION_DAYS)
            c = mem.count()
            print(f"✓ Memory: {c['facts']} facts ({c['pinned']} pinned{f', {new} new' if new else ''}), "
                  f"{c['people']} people, {c['face_prints']} face / {c['voice_prints']} voice prints; "
                  f"knows {c['cards']} pop-culture cards, {c['style']} style examples, {c['docs']} doc sections; "
                  f"{c['conversations']} past exchanges")
        except Exception as e:
            print(f"[memory unavailable] {e}")
        self.brain = Brain()
        from .sports import start_background_updates
        start_background_updates(every_minutes=15)
        self.eyes = None
        if config.FACE_ID:
            try:
                from .faces import Eyes
                self.eyes = Eyes(config.CAMERA_INDEX)
                known = ", ".join(self.eyes.known) or "nobody yet"
                print(f"✓ Eyes: camera on, faces I know: {known}")
            except Exception as e:
                print(f"[eyes unavailable] {e}")
        self.voices = None
        if getattr(config, "VOICE_ID", True):
            try:
                from .voices import Voices
                self.voices = Voices()
                known = ", ".join(self.voices.known) or "nobody yet"
                print(f"✓ Voice ID: voices I know: {known}")
            except Exception as e:
                print(f"[voice ID unavailable] {e}")
        self.body = Body(mini, self.eyes)
        self.body.start_voice_tracking(self.media.get_DoA,
                                       engaged=lambda: time.time() < self.awake_until and not self.asleep)
        self.awake_until = 0.0
        self.asleep = False
        self._play_end = 0.0
        self._play_lock = threading.Lock()
        self._waiting_since = None
        threading.Thread(target=self._chatter_loop, daemon=True).start()

    # --- speaking ------------------------------------------------------------
    def _play(self, audio) -> None:
        """Queue audio on the robot speaker and track when it will finish."""
        with self._play_lock:   # the thinking-chatter thread plays too
            self.media.push_audio_sample(audio)
            start = max(time.time(), self._play_end)
            self._play_end = start + len(audio) / self.voice.out_sr
            self.body.speaking_until = self._play_end

    def _chatter_loop(self) -> None:
        """While Max waits on his brain (thinking, web lookups, Hermes), fill the silence with
        little droid bee-boops, so you know he's working. Never over his own speech."""
        while True:
            time.sleep(0.1)
            since = self._waiting_since
            if (since is None or not getattr(config, "THINKING_SOUNDS", True)
                    or time.time() - since < config.THINKING_SOUNDS_AFTER
                    or time.time() < self._play_end):
                continue
            self._play(droid_chatter(self.voice.out_sr) * config.THINKING_SOUNDS_VOLUME)
            print("   🎶 bee-boop (thinking)", flush=True)
            time.sleep(random.uniform(0.9, 1.8) + max(0.0, self._play_end - time.time()))

    def _finish_speaking(self) -> None:
        """Wait until queued audio has played, then drop what the mic heard meanwhile."""
        while time.time() < self._play_end + 0.25:
            time.sleep(0.02)
        self.ears.flush()  # don't let Max hear his own voice

    def say(self, text: str) -> None:
        """Speak a fixed sentence and wait for it to finish."""
        print(f"🤖 Max: {text}")
        self._play(self.voice.synthesize(text))
        self._finish_speaking()

    def answer(self, question: str, name_heard: bool = True, seen: str = "") -> None:
        """Ask the brain and speak its reply sentence by sentence as it streams in."""
        self._set_state("answering")
        self.body.thinking()
        t0 = time.time()
        if getattr(self, "_t_heard_end", None):
            print(f"   ⏱ from end of speech to brain: {t0 - self._t_heard_end:.1f}s (whisper {getattr(self, 't_stt', 0):.1f}s)", flush=True)
            self._t_heard_end = None
        print("🤖 Max: ", end="", flush=True)
        t_first = t_brain = None
        spoken: list[str] = []
        hist = self.brain.history
        max_before = hist[-1]["content"] if hist and hist[-1]["role"] == "assistant" else ""
        try:
            first = True
            self._waiting_since = time.time()
            for sentence in self.brain.reply(question, name_heard=name_heard, seen=seen):
                self._waiting_since = None
                spoken.append(sentence)
                if first:
                    self.body.neutral()
                    first = False
                    t_brain = time.time() - t0
                print(sentence, end=" ", flush=True)
                self._play(self.voice.synthesize(sentence))
                if t_first is None:
                    t_first = time.time() - t0
                self._waiting_since = time.time()
        except Exception as e:
            print(f"\n[brain error] {e}")
            self._play(self.voice.synthesize("Oops, my brain isn't responding. Is LM Studio running?"))
        self._waiting_since = None
        if spoken:   # it was meant for Max: learn from it in the background
            from .learning import learn_async
            learn_async(question, " ".join(spoken), seen, max_before)
        stt = getattr(self, "t_stt", 0) or 0
        self.diag_timing = {"whisper": round(stt, 2), "first_words": round(t_brain or 0, 2),
                            "first_sound": round(t_first or 0, 2), "total": round(time.time() - t0, 2),
                            "t": time.time()}
        print(f"   (whisper {stt:.1f}s · first words {t_brain or 0:.1f}s · first sound {t_first or 0:.1f}s · total {time.time() - t0:.1f}s)")
        self._finish_speaking()
        self.body.neutral()

    # --- naps: mic and camera fully off for a while ----------------------------------
    def nap(self, seconds: float) -> None:
        """Turn the mic and camera off for `seconds`, then wake up by himself.

        Nothing is heard or seen meanwhile (the mic capture is stopped, the mic array isn't
        polled, the camera device is released), so he can't be woken by voice: the nap ends on
        time, or early with scripts/wake_max.sh. Reminders and timers still go off.
        """
        end = time.time() + seconds
        self.say(f"Okay. Mic and camera off for {say_length(seconds)}. "
                 f"I'll be back at {time.strftime('%-I:%M', time.localtime(end))}. Shh.")
        self._play(chirp("sleep")); self._finish_speaking()
        self._wake_now = False
        self.nap_until = end
        self.body.mic_off = True
        self._audio_off()
        if self.eyes is not None and hasattr(self.eyes, "camera_off"):
            self.eyes.camera_off()
        self.body.sleep()
        self._set_state("napping (mic and camera off)")
        print(f"   💤 napping until {time.strftime('%H:%M:%S', time.localtime(end))} (mic and camera off)", flush=True)
        try:
            while time.time() < end and not self._wake_now:
                time.sleep(1)
                if reminders.has_due():        # the speaker still works; the mic stays muted
                    self.announce_due()
        finally:
            if self.eyes is not None and hasattr(self.eyes, "camera_on"):
                self.eyes.camera_on()
            self._audio_on()
            self.body.mic_off = False
            self.nap_until = None
            self.asleep = False
            self.body.wake()
            time.sleep(1.5)
            self.ears.flush()
        print("   ☀️  nap over: mic and camera on", flush=True)
        self.say("Yawn! I'm back. Mic and camera are on.")

    # Mic off = the mic array's own gain to 0 (max/mic.py). The audio pipeline is never stopped:
    # the SDK runs mic and speaker in ONE pipeline, and restarting it left Max deaf and leaking.
    def _audio_off(self) -> None:
        from . import mic
        try:
            ok = mic.mute()
        except Exception as e:
            ok = False
            print(f"   [mic] mute failed: {e}", flush=True)
        print("   🎙  mic muted (hardware)" if ok else "   ⚠️  couldn't mute the mic in hardware; ignoring it instead",
              flush=True)

    def _audio_on(self) -> None:
        from . import mic
        try:
            if not mic.unmute():
                print("   ⚠️  mic unmute didn't take; check scripts/wake_max.sh / restart", flush=True)
        except Exception as e:
            print(f"   [mic] unmute failed: {e}", flush=True)
        time.sleep(0.2)
        self.ears.flush()

    def _nap_signals(self) -> None:
        """SIGUSR1 ends a nap early (scripts/wake_max.sh); SIGUSR2 asks for one
        (scripts/nap_max.sh writes the length to data/nap_request first)."""
        import signal

        def nap_request(*_):
            try:
                self._nap_request = float((config.ROOT / "data" / "nap_request").read_text().strip())
            except Exception:
                self._nap_request = 600.0
        signal.signal(signal.SIGUSR1, lambda *_: setattr(self, "_wake_now", True))
        signal.signal(signal.SIGUSR2, nap_request)

    # --- reminders ---------------------------------------------------------------
    def _due(self) -> bool:
        """Whether a reminder or timer is due (checked at most once a second)."""
        now = time.time()
        if now - getattr(self, "_last_due_check", 0) < 1.0:
            return False
        self._last_due_check = now
        return reminders.has_due()

    def announce_due(self) -> None:
        """Speak every reminder/timer that is due."""
        for item in reminders.pop_due():
            self.body.alert()
            self._play(chirp("wake")); self._play(chirp("wake"))
            if item.get("kind") == "timer":
                label = item["message"] if item["message"] != "timer" else ""
                self.say(f"Ding ding! Your {label + ' ' if label else ''}timer is done!")
            else:
                self.say(f"Hey {config.OWNER}, reminder: {item['message']}")
            self.awake_until = time.time() + config.FOLLOW_UP_SECONDS

    def warm_up_hermes(self) -> None:
        """Pre-load Hermes' big prompt into the model so the first real question is fast."""
        import threading

        def run():
            """Main loop: listen, transcribe, check the wake word, handle commands or answer."""
            if not hermes_link.is_up("local"):
                print("[hermes] not running; deep brain unavailable", flush=True)
                return
            try:
                from openai import OpenAI
                c = OpenAI(base_url=config.HERMES_AGENTS["local"] + "/v1", api_key=hermes_link._key(), timeout=300)
                t = time.time()
                c.chat.completions.create(model="hermes-agent", max_tokens=5,
                                          messages=[{"role": "user", "content": "System warm-up check. Reply with just: OK"}],
                                          extra_headers={"X-Hermes-Session-Id": "max-warmup", "X-Hermes-Session-Key": "max-warmup"})
                print(f"[hermes] deep brain warmed up in {time.time() - t:.0f}s", flush=True)
            except Exception as e:
                print(f"[hermes] warm-up failed: {e}", flush=True)
        threading.Thread(target=run, daemon=True).start()

    # --- eyes ------------------------------------------------------------------
    def _look_async(self, box: list) -> None:
        """Look at who's there in the background; the result is appended to box."""
        if self.eyes is None:
            return
        import threading
        threading.Thread(target=lambda: box.append(self.eyes.look()), daemon=True).start()

    def _who(self, looks: list, voice_note: str = "") -> str:
        """Camera note (most informative look: a recognised face beats an unknown one) + voice note."""
        from .faces import describe
        if self.eyes is None:
            return voice_note
        looks = [l for l in looks if l is not None]
        # A recognised face beats a clear unknown one, which beats a sideways/far one, which beats none.
        best = max(looks, key=lambda l: (bool(l and l[0]["name"]), bool(l and not l[0].get("unsure")), bool(l)),
                   default=[])
        names = [p["name"] or (f"? ({p['why']})" if p.get("unsure") else "?") for p in best]
        self.diag_sees = {"names": names, "t": time.time()}
        print(f"   👀 sees: {', '.join(names) if names else 'no one'}")
        return describe(best) + ("\n" + voice_note if voice_note else "")

    def _carry_over(self, seen: str) -> str:
        """Keep knowing who we're talking to between turns.

        A short reply ("Okay.") is too brief for voice ID, and in a dark room the camera often
        finds a face it can't name, so a single turn can carry no identity at all. If someone was
        recognised in the last CARRY_OVER seconds and this turn names nobody, it's still them."""
        from .learning import _confirmed, speaker_from
        now = time.time()
        if _confirmed(seen):
            self._last_speaker = (speaker_from(seen), now)
            return seen
        name, t = getattr(self, "_last_speaker", (None, 0.0))
        if name and now - t < getattr(config, "CARRY_OVER_SECONDS", 120):
            print(f"   🔁 still talking with {name} (recognised {now - t:.0f}s ago)")
            self._last_speaker = (name, now)
            return f"[Conversation: you recognised {name} {now - t:.0f} seconds ago in this conversation; it is still {name} talking.]"
        return seen

    def _hear_who(self, audio) -> str:
        """Voice note for the brain: whose voice is this?"""
        if self.voices is None or not self.voices.known:
            return ""
        from .voices import describe
        t = time.time()
        name, score = self.voices.identify(audio)
        self.diag_voice = {"name": name, "score": round(float(score), 2), "t": time.time()}
        print(f"   🗣  sounds like: {name or 'someone unknown'} (score {score:.2f}, {1000 * (time.time() - t):.0f} ms)")
        self._heard = (audio, self.voices.closest(audio) if name is None else (name, score))
        return describe(name, score, True)

    def _adapt_voice(self, seen: str) -> None:
        """Learn a little more of a voice whenever Max is sure who's talking: a strong voice match,
        or the camera recognised them while their voice is a plausible match (not someone else).
        Runs in the background; long-enough utterances only."""
        heard, self._heard = getattr(self, "_heard", None), None
        if not heard or self.voices is None:
            return
        audio, (vname, vscore) = heard
        if vname is None or len(audio) < config.VOICE_ADAPT_SECONDS * 16000:
            return
        face = re.search(r"\[Camera: the person in front of you is (?!someone)([^.\]]+)", seen)
        sure = vscore >= config.VOICE_ADAPT_SCORE or (
            face is not None and face.group(1).strip() == vname and vscore >= config.VOICE_ADAPT_WITH_FACE)
        if not sure:
            return

        def run():
            if self.voices.adapt(vname, audio):
                print(f"   🗣  learned a little more of {vname}'s voice ({len(self.voices.auto.get(vname, []))} picked up)")
        threading.Thread(target=run, daemon=True).start()

    def _name_for(self, text: str, mine: str) -> str | None:
        """Name in 'this is Sam' style phrases, or the owner for 'my face/voice'."""
        m = FACE_NAME_RE.search(text)
        name = m.group(1).capitalize() if m and m.group(1).lower() not in {"max", "me"} else None
        if name is None and re.search(rf"\bmy {mine}\b", text, re.I):
            name = config.OWNER
        return name

    # Short phrases to repeat (about three words: easy to say back), covering lots of speech sounds.
    VOICE_PHRASES = [
        "Good morning, Max.", "Turn it up.", "What time is it?", "Purple jazz zebras.",
        "Thanks, buddy.", "Call me later.", "Sunny afternoon walks.", "Five, six, seven.",
        "Check the weather.", "Shiny yellow umbrella.", "Play some music.", "Hello there, robot.",
    ]
    # Easy questions, answered in your own words: natural speech is what Max needs to learn.
    VOICE_QUESTIONS = [
        "What did you have for breakfast today?",
        "What are you working on right now?",
        "What's your favorite movie, and why?",
        "What kind of music do you like?",
        "If you could travel anywhere, where would you go?",
        "What's something that made you laugh recently?",
        "What would your perfect weekend look like?",
        "Tell me about a gadget you love.",
    ]
    def _listen_once(self, seconds: float = 12.0):
        """Capture one utterance, giving up if nobody starts talking within some seconds.
        Once they've started, let them finish (the deadline never cuts off someone mid-sentence)."""
        deadline = time.time() + seconds
        started: list[bool] = []
        return self.ears.listen(on_speech_start=lambda: started.append(True),
                                should_stop=lambda: not started and time.time() > deadline)

    def _ask_name(self):
        """Ask who we're meeting; return (name, audio of their answer) or (None, None)."""
        for attempt in range(2):
            self.say("Sure! What's your name?" if attempt == 0 else "Sorry, I didn't catch that. What's your name?")
            audio = self._listen_once()
            if audio is None:
                continue
            reply = self.ears.transcribe(audio).strip()
            print(f"🧑 New person: {reply}")
            m = FACE_NAME_RE.search(reply)
            words = re.findall(r"[A-Za-z]+", m.group(1) if m else reply)
            if words and words[-1].lower() not in {"max", "me", "is", "name"} and len(words) <= 4:
                return words[-1].capitalize(), audio
        return None, None

    def _voice_chat(self, prompt: str, target_s: float = 15.0, max_wait_s: float = 35.0) -> list[np.ndarray]:
        """Free talk: keep listening across pauses until ~target_s of speech (or max_wait_s)."""
        self.say(prompt)
        got: list[np.ndarray] = []
        total, end = 0.0, time.time() + max_wait_s
        while total < target_s and time.time() < end:
            audio = self._listen_once(seconds=min(8.0, end - time.time()))
            if audio is None:
                if got:
                    break             # they've stopped talking
                continue
            got.append(audio)
            total += len(audio) / 16000
        print(f"   🗣  free talk: {total:.0f}s in {len(got)} part(s)")
        return got

    def learn_voice(self, text: str) -> None:
        """Guided voice learning, about two minutes: nine short phrases to repeat (about three words
        each), four easy questions answered in your own words, then a self-test on a held-back clip."""
        if self.voices is None:
            self.say("Sorry, my voice recognition isn't working right now.")
            return
        clips: list[np.ndarray] = []
        name = self._name_for(text, "voice")
        if name is None:
            name, audio = self._ask_name()
            if name is None:
                self.say("Let's try again later. Just say: Max, learn a new voice.")
                return
            if audio is not None and len(audio) >= 16000:
                clips.append(audio)
            self.say(f"Nice to meet you, {name}!")
        self.say(f"Okay {name}! Two quick parts, about two minutes. First, repeat a few short phrases after me.")
        said: list[np.ndarray] = []
        for i, phrase in enumerate(random.sample(self.VOICE_PHRASES, 9), 1):
            for attempt in range(2):
                self.say(phrase if attempt == 0 else f"One more time: {phrase}")
                audio = self._listen_once(seconds=8.0)
                if audio is not None and len(audio) >= 0.4 * 16000:
                    said.append(audio)
                    break
            print(f"   🗣  phrase {i}/9 for {name}: {'ok' if len(said) and said[-1] is audio else 'missed'}")
        # Each phrase is too short to learn from alone: join them three at a time.
        clips += [np.concatenate(said[i:i + 3]) for i in range(0, len(said), 3) if len(said[i:i + 3]) >= 2]
        self.say("Nice! Now a few easy questions. Just answer in your own words.")
        for i, q in enumerate(random.sample(self.VOICE_QUESTIONS, 4), 1):
            got = self._voice_chat(q, target_s=8.0, max_wait_s=20.0)
            clips += got
            print(f"   🗣  answer {i}/4 for {name}: {sum(len(a) for a in got) / 16000:.0f}s")

        # Self-test: hold one answer back, learn from the rest, then see how well it matches.
        test = None
        if len(clips) >= 6:
            test = clips.pop(random.randrange(1, min(len(clips), 11)))
        n = self.voices.enroll(name, clips) if clips else 0
        print(f"   🗣  learned {n} voiceprints of {name} from {len(clips)} clips")
        self._play(chirp("wake"))
        if n < 3:
            self.say("Hmm, I didn't hear enough to remember your voice. Let's try again in a quiet moment.")
            return
        score = None
        if test is not None:
            e = self.voices.embed(test)
            if e is not None:
                who, score = self.voices.closest_emb(e)
                score = score if who == name else 0.0
                print(f"   🗣  self-test on a held-back clip: {score:.2f} (need {config.VOICE_MATCH})")
            self.voices.enroll(name, [test])         # then learn from it too
        if score is None:
            self.say(f"Got it! I'll know your voice now, {name}.")
        elif score >= config.VOICE_MATCH + 0.15:
            self.say(f"Got it, {name}! I tested myself on one of your answers and recognised you easily.")
        elif score >= config.VOICE_MATCH:
            self.say(f"Got it, {name}. I recognised you in my test, but only just. "
                     "Talking to me normally will help me learn more.")
        else:
            self.say(f"I learned your voice, {name}, but my own test didn't recognise you. "
                     "It might be noisy here. Let's try again in a quieter moment.")

    def sing(self, text: str) -> None:
        """Sing a little bee-boop song, antennas dancing on every note."""
        from . import songs
        if songs.wants_movie_theme(text):
            key = "fanfare"
            self.say("I can't sing the real movie themes, but here's my own space song in that spirit!")
        else:
            key = songs.pick(text)
            self.say(f"Ooh, okay! Here's {songs.SONGS[key]['title']}!")
        audio, starts = songs.render(key, self.voice.out_sr)
        self._play(audio)
        t0 = self._play_end - len(audio) / self.voice.out_sr
        print(f"   🎵 singing {key} ({len(audio) / self.voice.out_sr:.0f}s)")

        def dance():
            for i, st in enumerate(starts):
                time.sleep(max(0.0, t0 + st - time.time()))
                self.body.antennas = [0.6, -0.6] if i % 2 == 0 else [-0.6, 0.6]
            time.sleep(max(0.0, self._play_end - time.time()))
            self.body.antennas = [0.0, 0.0]
        threading.Thread(target=dance, daemon=True).start()
        self._finish_speaking()
        self.body.neutral()

    def forget_voice(self, text: str) -> None:
        """Handle 'Max, forget Sam's voice'."""
        m = FORGET_VOICE_RE.search(text)
        name = (m.group(2) or "").capitalize() or (config.OWNER if m.group(1).lower() == "my" else None)
        if name and self.voices and self.voices.forget(name):
            self.say(f"Okay, I've forgotten {name}'s voice.")
        else:
            self.say("I don't have that voice saved.")

    def learn_face(self, text: str) -> None:
        """Handle 'Max, learn my face' / 'learn this face, this is Sam'."""
        if self.eyes is None:
            self.say("Sorry, my camera isn't working right now.")
            return
        m = FACE_NAME_RE.search(text)
        name = m.group(1).capitalize() if m and m.group(1).lower() not in {"max", "me"} else None
        if name is None and re.search(r"\bmy face\b", text, re.I):
            name = config.OWNER
        if name is None:
            self.say("Whose face is it? Say something like: Max, learn this face, this is Sam.")
            return
        # First find them: turn toward the voice, hold that direction (no drifting back to centre)
        # and wait for an actual face, not just a body, before learning anything.
        angle = getattr(self, "_voice_from", None)
        if angle is not None:
            self.body.turn_toward(angle)
        self.body.hold_gaze(60)
        try:
            self.say(f"Okay {name}, let me find you. Look at me.")
            t0 = time.time()
            while time.time() - t0 < 8 and time.time() - getattr(self.eyes, "last_face_t", 0) > 0.5:
                time.sleep(0.2)
            if time.time() - getattr(self.eyes, "last_face_t", 0) > 0.5:
                print("   👀 learn face: no face found to learn")
                body_seen = time.monotonic() - self.body._face_seen < 2
                self.say("I can see you, but from here your face is too small or too dark for me to learn. "
                         "Come a little closer, or turn on a light, and ask me again." if body_seen else
                         "I can't see your face from here. Come sit in front of me, and ask me again.")
                return
            self._learn_face_views(name)
        finally:
            self.body.hold_gaze(0)

    def _learn_face_views(self, name: str) -> None:
        """Collect views from several angles (the camera keeps following the face meanwhile)."""
        # Several angles, not just straight on: a turned head otherwise looks like a stranger.
        n = 0
        for prompt, secs in ((f"Found you, {name}! Look right at me for a few seconds.", 4.0),
                             ("Now turn your head a little to your left.", 3.0),
                             ("And a little to your right.", 3.0),
                             ("Now tilt your chin up a bit, like you're looking over me.", 3.0)):
            self.say(prompt)
            got = self.eyes.enroll(name, seconds=secs)
            print(f"   👀 {got} views: {prompt}")
            n += got
        print(f"   👀 learned {n} views of {name}")
        if n >= 3:
            self._play(chirp("wake"))
            self.say(f"Got it! I'll recognize you now, {name}.")
        else:
            self.say("Hmm, I couldn't get a good look. Make sure your face is well lit and close to me, then try again.")

    def forget_face(self, text: str) -> None:
        """Handle 'Max, forget Sam's face'."""
        m = FORGET_FACE_RE.search(text)
        name = (m.group(2) or "").capitalize() or (config.OWNER if m.group(1).lower() == "my" else None)
        if name and self.eyes and self.eyes.forget(name):
            self.say(f"Okay, I've forgotten {name}'s face.")
        else:
            self.say("I don't have that face saved.")

    # --- health ------------------------------------------------------------------
    def _set_state(self, state: str) -> None:
        """Record what Max is doing now, for the health log."""
        self.state, self.state_t = state, time.time()

    def _health_loop(self) -> None:
        """Every 30 s, one log line that shows whether Max can hear, see and think."""
        import resource
        while True:
            time.sleep(30)
            try:
                h = self.ears.take_health()
                b = self.body
                face = time.monotonic() - b._face_seen if b._face_seen else None
                mem = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**30
                cam = ""
                if self.eyes is not None:
                    if getattr(self.eyes, "_off", False):
                        cam = " (camera off)"
                    elif not getattr(self.eyes, "camera_awake", True):
                        cam = " (camera resting)"
                    elif getattr(self.eyes, "_frame_t", 0):
                        cam = f" (camera frame {time.time() - self.eyes._frame_t:.1f}s old)"
                napping = self.body.mic_off
                ru = resource.getrusage(resource.RUSAGE_SELF)
                cpu_s = ru.ru_utime + ru.ru_stime
                cpu = (cpu_s - getattr(self, "_cpu_last", (cpu_s, time.time() - 1))[0]) / max(
                    1e-6, time.time() - getattr(self, "_cpu_last", (cpu_s, time.time() - 1))[1])
                self._cpu_last = (cpu_s, time.time())
                try:
                    import psutil
                    rss = psutil.Process().memory_info().rss / 2**30
                except Exception:
                    rss = None
                self.diag_health = {"mic_rate": round(h["rate"]), "mic_peak": round(h["peak"], 3),
                                    "speech": round(h["vad"], 2), "cpu": round(100 * cpu), "peak_mem_gb": round(mem, 2),
                                    "mem_gb": None if rss is None else round(rss, 2), "t": time.time()}
                print(f"   [health {time.strftime('%H:%M:%S')}] {self.state} for {time.time() - self.state_t:.0f}s · "
                      + ("mic OFF · " if napping else f"mic {h['rate'] / 1000:.1f}k/s peak {h['peak']:.3f} speech {h['vad']:.2f} · ") +
                      f"face {'never' if face is None else f'{face:.0f}s ago'}{cam} head yaw {b._yaw:+.0f}° "
                      f"voice {'?' if not b.doa else f'{math.degrees(math.pi / 2 - b.doa[0]):+.0f}°'} · "
                      f"cpu {100 * cpu:.0f}% · peak mem {mem:.1f} GB", flush=True)
            except Exception as e:
                print(f"   [health] {e}", flush=True)

    # --- main loop -------------------------------------------------------------
    def run(self) -> None:
        """Main loop: listen, transcribe, check the wake word, handle commands or answer."""
        import threading
        self._set_state("starting")
        self._nap_request: float | None = None
        self._wake_now = False
        self.nap_until = None
        self._nap_signals()
        if getattr(config, "DIAG_ENABLED", False):
            from . import diag
            diag.serve(self, config.DIAG_PORT)
        from . import mic
        mic.ensure_unmuted()
        threading.Thread(target=self._health_loop, daemon=True).start()
        self.mini.enable_wobbling()
        if config.FACE_TRACKING:
            try:
                self.mini.start_head_tracking(weight=0.8)
            except Exception as e:
                print(f"[face tracking unavailable] {e}")
        self.body.alert()
        self.brain.warm_up()
        if config.HERMES_ENABLED:
            self.warm_up_hermes()
        self.say("Beep boop! Hi, I'm Max. Just say my name whenever you need me.")
        print("\n👂 Listening… (say 'Max' to talk, Ctrl-C to quit)\n")

        while True:
            doa = None
            started = time.time()
            looks: list = []

            def on_start():
                nonlocal doa, started
                started = time.time()
                doa = self.body.doa       # latest reading (the body's voice tracker polls the mic array)
                self._look_async(looks)

            self._set_state("listening")
            audio = self.ears.listen(on_speech_start=on_start,
                                     should_stop=lambda: self._due() or self._nap_request is not None)
            if audio is None:
                if self._nap_request is not None:
                    seconds, self._nap_request = self._nap_request, None
                    self.nap(max(10.0, min(12 * 3600.0, seconds)))
                    continue
                self.announce_due()
                continue
            self._look_async(looks)  # look again at the end, while Whisper works
            t_heard = time.time()
            self._set_state("transcribing")
            text = self.ears.transcribe(audio)
            self._set_state("deciding")
            self.t_stt = time.time() - t_heard
            if text.lower() in PHANTOMS:
                continue
            heard_name, rest = find_wake_word(text)
            awake = started < self.awake_until  # judged by when you *started* talking

            nap = parse_nap(text) if (heard_name or awake or self.asleep) else None
            if nap is not None and (heard_name or awake):
                print(f"🧑 You: {text}")
                if nap == 0:
                    self.say("Sure. For how long? Say something like: Max, sleep for thirty minutes.")
                    self.awake_until = time.time() + config.FOLLOW_UP_SECONDS
                else:
                    self.nap(nap)
                    self.awake_until = time.time() + config.FOLLOW_UP_SECONDS
                continue

            if self.asleep:
                if heard_name:
                    print(f"🧑 You: {text}")
                    self.asleep = False
                    self.body.wake()
                    time.sleep(1.5)
                    self.say("Yawn. I'm awake! What's up?")
                    self.awake_until = time.time() + config.FOLLOW_UP_SECONDS
                continue

            if not (heard_name or awake):
                vs = self.voices.score(audio) if self.voices else ""
                print(f"   (heard, not for me: {text!r}){'  [' + vs + ']' if vs else ''}")
                continue

            print(f"🧑 You: {text}")
            self._t_heard_end = t_heard
            if heard_name:
                self.body.alert()
                angle = self.body.voice_angle(started, t_heard)
                self._voice_from = angle
                if angle is not None:
                    print(f"   🎯 voice from {math.degrees(math.pi / 2 - angle):+.0f}° (+ = his left)")
                    if config.TURN_TO_VOICE:
                        self.body.turn_toward(angle)

            if SLEEP_RE.search(text):
                self.say("Okay, going to sleep. Say my name to wake me up.")
                self._play(chirp("sleep")); self._finish_speaking()
                self.body.sleep()
                self.asleep, self.awake_until = True, 0.0
                continue
            if SING_RE.search(text):
                self.sing(text)
                self.awake_until = time.time() + config.FOLLOW_UP_SECONDS
                continue
            if LEARN_VOICE_RE.search(text) or NEW_PERSON_RE.search(text):
                self.learn_voice(text)
                self.awake_until = time.time() + config.FOLLOW_UP_SECONDS
                continue
            if FORGET_VOICE_RE.search(text):
                self.forget_voice(text)
                self.awake_until = time.time() + config.FOLLOW_UP_SECONDS
                continue
            if LEARN_FACE_RE.search(text):
                self.learn_face(text)
                self.awake_until = time.time() + config.FOLLOW_UP_SECONDS
                continue
            if FORGET_FACE_RE.search(text):
                self.forget_face(text)
                self.awake_until = time.time() + config.FOLLOW_UP_SECONDS
                continue
            if FORGET_RE.search(text):
                self.brain.forget()
                self.say("Okay! Fresh start. My memory is all shiny and new.")
                self.awake_until = time.time() + config.FOLLOW_UP_SECONDS
                continue
            if heard_name and len(rest.split()) == 0:
                self._play(chirp("wake"))
                self.say(random.choice(["Yes?", "I'm listening!", "Beep! What's up?", "Hi! How can I help?"]))
            else:
                seen = self._who(looks, self._hear_who(audio))
                self._adapt_voice(seen)
                self.answer(text, name_heard=heard_name, seen=self._carry_over(seen))
            self.awake_until = time.time() + config.FOLLOW_UP_SECONDS


def _skip_sdk_camera() -> None:
    """Never connect to the daemon's camera feed.

    Max reads the camera himself (max/faces.py). While any client is attached to the daemon's
    camera IPC feed, reachy-mini-daemon 1.16 grows by ~60 MB/s (12 GB within minutes, which
    pushed the Mac into swap and made every answer take 40 s). Patching the init (rather than
    closing the feed afterwards) also covers the SDK re-creating media after a reconnect.
    """
    from reachy_mini.media import media_manager
    media_manager.MediaManager._init_camera = lambda self, *a, **k: None


def _own_media(mini: ReachyMini) -> None:
    """Run the robot's mic and speaker inside Max's process, with the daemon's media switched off.

    By default the daemon keeps its own media server running (mic capture, camera, H.264/Opus
    encoders for WebRTC) next to Max's local audio pipeline. Two capturers on the one USB
    mic left Max's pipeline stuck in "Can't record audio fast enough" after ~10 minutes, and
    then he heard nothing at all. The daemon's camera feed is also what leaked memory. Max
    needs none of it: connecting with media_backend="no_media" makes the SDK ask the daemon to
    release the hardware (it is handed back when Max exits), then we open local audio ourselves.
    """
    from reachy_mini.media.media_manager import MediaBackend, MediaManager
    mini.media_manager = MediaManager(backend=MediaBackend.LOCAL)


def _record_crashes() -> None:
    """Leave a trace if Max dies: Python stacks on a hard crash, a line on SIGTERM.

    On 2026-12-18 Max vanished with no error and no crash report; these make the next time
    explainable. Traces go to data/crash_traces.log (kept across restarts, git-ignored).
    """
    import faulthandler
    import signal
    from pathlib import Path
    log = Path(__file__).resolve().parent.parent / "data" / "crash_traces.log"
    log.parent.mkdir(exist_ok=True)
    f = open(log, "a", buffering=1)
    f.write(f"--- Max started {time.strftime('%Y-%m-%d %H:%M:%S')} (pid {__import__('os').getpid()})\n")
    faulthandler.enable(file=f, all_threads=True)    # segfaults, aborts, bus errors

    def on_term(signum, _frame):
        print(f"\n⚠️  {time.strftime('%H:%M:%S')} Max got SIGTERM: something asked him to stop", flush=True)
        raise SystemExit(143)
    signal.signal(signal.SIGTERM, on_term)


def main() -> None:
    """Entry point: claim the robot's media for this process, start Max, clean up on Ctrl-C."""
    if getattr(config, "DIAG_ENABLED", False):
        from .diag import LogBuffer
        LogBuffer.install()               # keep the log for the MaxMonitor app
    _record_crashes()
    exit_code = 0
    _skip_sdk_camera()
    if config.REQUIRE_ROBOT_SPEAKER:
        check_robot_speaker()
    with ReachyMini(media_backend="no_media") as mini:
        _own_media(mini)
        bot = Max(mini)
        try:
            bot.run()
        except KeyboardInterrupt:
            print("\nBye!")
            try:
                bot.media.stop_recording()
                bot.media.stop_playing()
                mini.disable_wobbling()
                mini.stop_head_tracking()
            except Exception:
                pass
        except MicStalled as e:
            # Don't touch the audio pipeline here: a fresh process sets it up properly.
            print(f"\n🔁 {time.strftime('%H:%M:%S')} {e}: restarting Max so his hearing comes back", flush=True)
            exit_code = MicStalled.EXIT_CODE
            try:
                mini.disable_wobbling()
                mini.stop_head_tracking()
            except Exception:
                pass
    if exit_code:
        sys.exit(exit_code)


if __name__ == "__main__":
    main()
