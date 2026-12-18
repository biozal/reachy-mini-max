"""Max's brain: a local LLM in LM Studio, streamed sentence by sentence, with internet tools."""
from __future__ import annotations

import re
import time
from datetime import datetime
from typing import Iterator

from openai import OpenAI

from . import config
from . import hermes_link
from .tools import FILLERS, TOOLS, run_tool

# "Codex" only when the owner says it (Whisper may write it a few ways).
CODEX_RE = re.compile(r"\b(codex|codecs|code x|kodex|codex's)\b", re.I)

# Split after . ! ? but not after common abbreviations ("St. Brown", "Mr. Smith", "a.m.").
_SENTENCE_END = re.compile(r"(?<!\bSt\.)(?<!\bMr\.)(?<!\bMs\.)(?<!\bDr\.)(?<!\bJr\.)(?<!\bSr\.)"
                           r"(?<!\bvs\.)(?<!\bMrs\.)(?<!\b[A-Z]\.)(?<=[.!?])\s+")
_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿️]")
_SPOKEN = [(r"°\s*F\b", " degrees"), (r"°\s*C\b", " degrees Celsius"), (r"°", " degrees"),
           (r"%", " percent"), (r"\bmph\b", "miles per hour"), (r"\bkm/h\b", "kilometers per hour")]


def clean_for_speech(text: str) -> str:
    """Strip what shouldn't be spoken (emoji, links, markdown, [private notes]) and spell out symbols."""
    text = _EMOJI.sub("", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)   # markdown links -> just the words
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"\[[^\]]*\]?", "", text)   # private notes like [Camera: ...] / [Now: ...] are never spoken
    text = re.sub(r"[*_#`>~\]|]", " ", text)   # markdown, and the | separators of his memory notes
    for pat, rep in _SPOKEN:
        text = re.sub(pat, rep, text)
    text = re.sub(r"\s+([.,!?;:])", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


# Rocky's question marker at the end of a sentence ("You eat lunch, question?"), and the start of
# a sentence that really is a question (to keep its question mark if the marker is removed).
_ROCKY_Q = re.compile(r",?\s+question\s*([.?!])\s*$", re.I)
_ASKING = re.compile(r"\s*(do|does|did|are|is|was|were|can|could|will|would|should|have|has|want|"
                     r"what|who|where|when|why|how|which|you)\b", re.I)


def persona() -> str:
    """Max's character from knowledge/local/persona.md (if present) or knowledge/persona.md:
    the part after the '---' line, with {OWNER} filled in."""
    for p in (config.KNOWLEDGE_DIR / "local" / "persona.md", config.KNOWLEDGE_DIR / "persona.md"):
        if p.exists():
            text = p.read_text()
            text = text.split("\n---\n", 1)[1] if "\n---\n" in text else text
            return text.strip().replace("{OWNER}", config.OWNER) + "\n"
    return ""


class Brain:
    """Max's fast brain: chat with the local LLM, tool calls, hand-off to Hermes/Codex, short-term history."""
    def __init__(self):
        self.client = OpenAI(base_url=config.LLM_BASE_URL, api_key="lm-studio")
        self.history: list[dict] = []
        self._turn_times: list[float] = []   # when each history exchange happened

    def warm_up(self) -> None:
        """Run the exact system prompt + tools through the model once, in the background.

        The first request after the model loads (or after a macOS update clears the GPU shader
        cache) took ~55 s; afterwards LM Studio's prompt cache makes answers start in ~1 s.
        """
        import threading

        def run():
            t = time.time()
            try:
                self.client.chat.completions.create(
                    model=config.LLM_MODEL, max_tokens=1, reasoning_effort=config.LLM_REASONING,
                    messages=[{"role": "system", "content": self._system()},
                              {"role": "user", "content": "[warm-up] Reply with just: OK"}],
                    tools=[t for t in TOOLS if config.HERMES_ENABLED or t["function"]["name"] != "ask_hermes"]
                    if config.INTERNET_TOOLS else None)
                print(f"[brain] fast brain warmed up in {time.time() - t:.0f}s", flush=True)
            except Exception as e:
                print(f"[brain] warm-up failed: {e}", flush=True)
        threading.Thread(target=run, daemon=True).start()

    def _system(self) -> str:
        """System prompt: personality + pinned facts from long-term memory + live team summary."""
        from .sports import summary
        try:
            from .memory import get_memory
            facts = get_memory().pinned()
        except Exception as e:                     # no database: fall back to the profile text
            print(f"[memory] unavailable ({e}); using max/profile.py facts", flush=True)
            facts = [ln.strip().lstrip("- ") for ln in config.ABOUT_OWNER.splitlines() if ln.strip()]
        mem = "\n".join(f"- {f}" for f in facts)
        mem = f"\n\nWhat you know about {config.OWNER} and the household (long-term memory; background for you, never recite it, speak of it naturally):\n{mem}" if mem else ""
        return f"{config.PERSONALITY}\n{persona()}{mem}\n\n{summary()}"

    def _recall_note(self, user_text: str) -> str:
        """Notes for this message from the memory database: related facts ([Memory: ...]),
        pop-culture cards to riff on ([Pop culture: ...]) and example replies in Max's voice
        ([Style examples: ...]). One query embedding serves all three searches."""
        try:
            from .memory import get_memory
            mem = get_memory()
            # Without his own name: "Good morning Max" shouldn't pull up Mad Max and Max Headroom.
            query = re.sub(r"\b(hey|hi|ok|okay)?\s*max\b[,.!?]*", " ", user_text, flags=re.I).strip() or user_text
            vec = mem.query_vector(query)
            if vec is None:
                return ""
            facts = mem.search(user_text, vec=vec)
            cards = mem.search_knowledge(vec, "card", config.REFERENCES_TOP_K, config.REFERENCES_MIN_SIM)
            style = mem.search_knowledge(vec, "style", config.STYLE_TOP_K, config.STYLE_MIN_SIM)
            docs = mem.search_knowledge(vec, "doc", config.DOCS_TOP_K, config.DOCS_MIN_SIM, query=query)
            # Exchanges still in the live history are already in front of the model: skip them.
            window = self._turn_times[-config.HISTORY_TURNS:]
            talks = mem.search_conversations(query, k=2, min_sim=config.CONVERSATION_MIN_SIM, vec=vec,
                                             before=window[0] if window else None) \
                if config.LOG_CONVERSATIONS else []
        except Exception as e:
            print(f"[memory] search failed: {e}", flush=True)
            return ""
        notes = ""
        if facts:
            print(f"   🧠 recalled: {'; '.join(h['text'][:50] for h in facts)}", flush=True)
            notes += "[Memory (background for you: never recite these, say what matters in your own words): " + " | ".join(h["text"] for h in facts) + "]\n"
        if cards:
            print(f"   🎬 references: {', '.join(c['title'] for c in cards)}", flush=True)
            notes += "[Pop culture you could riff on, only if it fits naturally: " + " | ".join(c["text"] for c in cards) + "]\n"
        if talks:
            print(f"   💬 earlier: {len(talks)} related exchange(s)", flush=True)
            notes += ("[Earlier conversations that may be relevant (for what was said only; don't copy your old "
                      "wording or tone): " + " | ".join(talks) + "]\n")
        if docs:
            print(f"   📚 docs: {', '.join(d['title'][:40] for d in docs)}", flush=True)
            notes += ("[Docs: sections from documentation you studied that may answer this; use search_docs "
                      "for more: " + " | ".join(d["text"] for d in docs) + "]\n")
        if style:
            notes += "[Style examples: " + " | ".join(s["text"] for s in style) + "]\n"
        return notes

    @staticmethod
    def _person_note(seen: str) -> str:
        """For someone other than the owner: what Max has learned about them (the owner's essentials
        are pinned in the system prompt already)."""
        from .learning import _confirmed, speaker_from
        if not _confirmed(seen):
            return ""
        name = speaker_from(seen)
        if name.lower() == config.OWNER.lower():
            return ""
        try:
            from .memory import get_memory
            facts = get_memory().facts_about(name)
        except Exception:
            return ""
        return f"[What you know about {name}: " + " | ".join(facts) + "]\n" if facts else ""

    def _curiosity(self, user_text: str, seen: str) -> tuple[str, dict, str] | None:
        """(name, question, note) when Max should ask this identified person a get-to-know question."""
        from . import curiosity
        from .learning import _confirmed, speaker_from
        if not _confirmed(seen):
            return None
        name = speaker_from(seen)
        try:
            q = curiosity.offer(name, name.lower() == config.OWNER.lower(), user_text, len(self._turn_times))
        except Exception as e:
            print(f"   [curiosity] {e}", flush=True)
            return None
        return (name, q, curiosity.note(name, q)) if q else None

    @staticmethod
    def _tone_note(seen: str) -> str:
        """[Tone: ...] note: full sarcasm for the owner, a light touch for anyone else."""
        owner = config.OWNER
        level = {"full": "full sarcasm and wit", "medium": "sarcastic, one notch gentler than full",
                 "light": "only a light, friendly touch of teasing",
                 "none": "no sarcasm, just warm and helpful"}
        if (f"sounds like {owner}." in seen or f"person in front of you is {owner}." in seen
                or f"it is still {owner} talking" in seen):
            return (f"[Tone: this is {owner}, your friend: {level[config.SASS_OWNER]}, but never about him being "
                    "kind or nice to you: kindness gets warmth back, Rocky style. Never end by asking what he "
                    "needs.]\n")
        # Someone else positively recognised, or an unknown face at the camera. (An unknown
        # voice alone doesn't count: voice ID misses the owner too often.)
        import re
        names = re.findall(r"(?:sounds like|person in front of you is) ([^.\]]+)", seen)
        if any(n != owner and "don't recognise" not in n for n in names) or "someone you don't recognise" in seen:
            return f"[Tone: this may not be {owner}: {level[config.SASS_OTHERS]}.]\n"
        return f"[Tone: probably {owner}, not confirmed: {level['medium' if config.SASS_OWNER == 'full' else config.SASS_OWNER]}.]\n"

    def _deep(self, agent: str, request: str, user_text: str) -> Iterator[str]:
        """Let Hermes (or Codex) answer, speaking its reply sentence by sentence."""
        if not hermes_link.is_up(agent):
            yield ("Codex isn't connected yet." if agent == "codex"
                   else "My deeper brain, Hermes, isn't running right now.")
            return
        spoken, pending = [], ""
        try:
            for item in hermes_link.ask(agent, request):
                if item is hermes_link.STILL_THINKING:
                    yield "Still working on it, hang tight!"
                    continue
                pending += item
                parts = _SENTENCE_END.split(pending)
                for sentence in parts[:-1]:
                    if s := clean_for_speech(sentence):
                        spoken.append(s); yield s
                pending = parts[-1]
            if s := clean_for_speech(pending):
                spoken.append(s); yield s
        except Exception as e:
            print(f"\n[{agent} error] {e}", flush=True)
            msg = str(e).lower()
            if agent == "codex" and ("auth" in msg or "login" in msg or "401" in msg or "403" in msg):
                yield "Codex needs to be signed in first."
            else:
                yield "Oops, my deeper brain had a hiccup. Try again in a moment."
        self._turn_times.append(time.time())
        self.history += [{"role": "user", "content": user_text},
                         {"role": "assistant", "content": " ".join(spoken)}]

    def reply(self, user_text: str, name_heard: bool = True, seen: str = "") -> Iterator[str]:
        """Yield Max's answer one speakable sentence at a time (see _reply), keeping Rocky's
        "..., question?" habit to at most one per answer."""
        used = False
        for sentence in self._reply(user_text, name_heard, seen):
            m = _ROCKY_Q.search(sentence)
            if m:
                if used or m.group(1) != "?" or not _ASKING.match(sentence):
                    asking = _ASKING.match(sentence)
                    sentence = sentence[:m.start()] + ("?" if asking else ".")
                else:
                    used = True
            yield sentence

    def _reply(self, user_text: str, name_heard: bool = True, seen: str = "") -> Iterator[str]:
        """Yield Max's answer one speakable sentence at a time (looking things up if needed).

        If name_heard is False (a follow-up without "Max"), Max may decide it wasn't meant for him
        and stay silent (yields nothing).
        """
        if config.HERMES_ENABLED and CODEX_RE.search(user_text):
            print("\n   🧠 → Codex", flush=True)
            yield FILLERS["ask_codex"]
            # Remove the "ask/use Codex" instruction itself so Codex just answers the request.
            req = re.sub(r"^\s*(hey\s+)?(max|maxie)[,.!]?\s*", "", user_text, flags=re.I)
            req = re.sub(r"\b(can you |could you |please )?(ask|use|have|tell|let)\s+(codex|codecs|code x|kodex)\s*(to|and|about|for|,)?\s*",
                         "", req, flags=re.I)
            req = CODEX_RE.sub("", req).strip(" ,.") or user_text
            yield from self._deep("codex", req, user_text)
            return
        messages = [{"role": "system", "content": self._system()}]
        messages += self.history[-config.HISTORY_TURNS * 2:]
        prompt = user_text
        if not name_heard:
            prompt = ("[Heard nearby without your name. If this is clearly NOT said to you (background "
                      "talk, TV, someone talking to another person), reply with only the word SILENT. "
                      "If it continues your conversation, answer normally.]\n" + user_text)
        now = datetime.now().strftime("%A, %B %-d, %Y at %-I:%M %p")
        t_notes = time.perf_counter()
        recalled = self._recall_note(user_text) + self._tone_note(seen)
        recalled += self._person_note(seen)
        curious = self._curiosity(user_text, seen) if name_heard or self._turn_times else None
        if curious:
            recalled += curious[2]
        t_notes = time.perf_counter() - t_notes
        messages.append({"role": "user", "content": f"[Now: {now}]\n{seen + chr(10) if seen else ''}{recalled}{prompt}"})
        spoken: list[str] = []

        for _round in range(4):  # at most a few lookups per question
            t_ask, t_tok = time.perf_counter(), None
            stream = self.client.chat.completions.create(
                model=config.LLM_MODEL, messages=messages, stream=True,
                temperature=config.LLM_TEMPERATURE, max_tokens=config.LLM_MAX_TOKENS,
                reasoning_effort=config.LLM_REASONING,
                tools=[t for t in TOOLS if config.HERMES_ENABLED or t["function"]["name"] != "ask_hermes"]
                if config.INTERNET_TOOLS else None,
            )
            text, pending, calls = "", "", {}
            for chunk in stream:
                delta = chunk.choices[0].delta if chunk.choices else None
                if delta is None:
                    continue
                if t_tok is None and (delta.content or delta.tool_calls):
                    t_tok = time.perf_counter() - t_ask
                    print(f"   ⏱ notes {t_notes:.2f}s · model first token {t_tok:.2f}s", flush=True)
                for tc in delta.tool_calls or []:
                    c = calls.setdefault(tc.index, {"id": "", "name": "", "args": ""})
                    c["id"] = tc.id or c["id"]
                    if tc.function and tc.function.name:
                        c["name"] += tc.function.name
                    if tc.function and tc.function.arguments:
                        c["args"] += tc.function.arguments
                if delta.content:
                    text += delta.content
                    pending += delta.content
                    if not name_heard and len(text.strip()) < 7 and "SILENT".startswith(text.strip()[:6].upper() or "S"):
                        continue  # hold back until we know whether it's SILENT
                    if not name_heard and text.strip().upper().startswith("SILENT"):
                        return
                    parts = _SENTENCE_END.split(pending)
                    for sentence in parts[:-1]:
                        if s := clean_for_speech(sentence):
                            spoken.append(s)
                            yield s
                    pending = parts[-1]
            if not name_heard and text.strip().upper().startswith("SILENT"):
                print("   (decided it wasn't meant for me)", flush=True)
                return
            if s := clean_for_speech(pending):
                spoken.append(s)
                yield s

            if not calls:
                break
            hand = next((c for c in calls.values() if c["name"] == "ask_hermes"), None)
            if hand and config.HERMES_ENABLED:
                import json as _json
                try:
                    req = _json.loads(hand["args"] or "{}").get("request") or user_text
                except Exception:
                    req = user_text
                print(f"\n   🧠 → Hermes: {req}", flush=True)
                if not text.strip():
                    yield FILLERS["ask_hermes"]
                yield from self._deep("local", req, user_text)
                return
            # Say something while we look it up, so Max isn't silent.
            if not text.strip():
                yield FILLERS.get(calls[min(calls)]["name"], "One moment!")
            messages.append({"role": "assistant", "content": text or None, "tool_calls": [
                {"id": c["id"] or f"call_{i}", "type": "function",
                 "function": {"name": c["name"], "arguments": c["args"] or "{}"}}
                for i, c in sorted(calls.items())]})
            for i, c in sorted(calls.items()):
                messages.append({"role": "tool", "tool_call_id": c["id"] or f"call_{i}",
                                 "content": run_tool(c["name"], c["args"])})

        if curious:
            from . import curiosity
            curiosity.asked(curious[0], curious[1], " ".join(spoken))
        # Keep only the spoken conversation in long-term history (not raw web pages).
        self._turn_times.append(time.time())
        self.history += [{"role": "user", "content": user_text},
                         {"role": "assistant", "content": " ".join(spoken)}]

    def forget(self) -> None:
        """Clear the short-term conversation history."""
        self.history.clear()
        self._turn_times.clear()
