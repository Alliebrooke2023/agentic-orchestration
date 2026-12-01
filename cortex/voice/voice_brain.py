# %USERPROFILE%\AISuite\jarvis2\voice_brain.py
"""What JARVIS does with one spoken sentence. No audio in here, so it's easy to test.

- "that" / "this one" -> the HUD panel your index finger aimed at in the last few seconds
- "run that" on a command panel -> HUD command, after YES (voice "yes" or thumbs-up)
- risky words (kill, delete, shutdown...) -> asks YES before anything reaches JARVIS
- everything else -> JARVIS /api/chat, reply is spoken
- if JARVIS's own reply asks for YES, a spoken "yes" sends YES back to JARVIS
- "switch to local" / "switch to cloud" / "switch to <backend>" -> JARVIS /api/backend. Local switches at once;
  a cloud backend asks YES first, because your prompts would then leave this PC
- "what model are you on" -> the backend JARVIS is using and the ones it has
"""
import json
import re
import threading
import time
import urllib.error
import urllib.request

DEICTIC = re.compile(r"\b(that one|this one|those|these|that|this)\b", re.I)
LOCAL = re.compile(r"^(?:please\s+)?(?:(run|do|start|check|fire|trigger)\s+)?(?:that|this)(?:\s+one)?(?:\s+(?:please|now))?$", re.I)
WAKE_ECHO = re.compile(r"^\s*(?:(?:hey|hi|ok|okay|a)\s+)?jarvis\b[\s,.!?:-]*", re.I)
SWITCH = re.compile(r"^(?:please\s+)?(?:switch|change|swap|go|move|flip)(?:\s+(?:over|back))?(?:\s+(?:to|into))?\s+(?:the\s+)?"
                    r"([a-z0-9][a-z0-9 ._-]{0,40}?)(?:\s+(?:mode|backend|model|brain))?$", re.I)
STATUS = re.compile(r"^(?:what|which)\s+(?:model|backend|brain|mode)\b.*|^(?:list|show)\s+(?:the\s+)?(?:models|backends)$", re.I)
LOCAL_WORDS = ("local", "offline", "home", "private")
CLOUD_WORDS = ("cloud", "online", "remote", "internet")
LOCAL_BACKENDS = ("ollama", "local", "llama", "lmstudio", "mock")   # names that never leave this PC
CLOUD_PREFER = ("openrouter", "claude", "anthropic", "openai", "gpt", "gemini", "google", "cloud")
ASK_YES = re.compile(r"\b(?:say|reply|type|answer)\s+\"?YES\b|\(YES/no\)|\[YES\]", re.I)


def clean(text):
    t = WAKE_ECHO.sub("", (text or "").strip()).strip()
    return re.sub(r"[\s.!?,]+$", "", t).strip()


def has_word(text, words):
    low = " " + re.sub(r"[^a-z' ]+", " ", text.lower()) + " "
    return next((w for w in words if f" {w.lower()} " in low), None)


def has_risky(text, words):
    """Like has_word, but a risky word also matches its other forms: kill -> kills, killing, killed,
    and delete -> deleting, deleted (a trailing e drops before -ing)."""
    low = re.sub(r"[^a-z' ]+", " ", text.lower())
    for w in words:
        parts = [re.escape(p[:-1] if len(p) > 3 and p.endswith("e") else p) + r"\w*" for p in w.lower().split()]
        if re.search(r"\b" + r"\s+".join(parts) + r"\b", low):
            return w
    return None


def reply_text(r):
    if isinstance(r, str):
        return r
    if isinstance(r, dict):
        for k in ("reply", "text", "message", "answer", "output", "content", "response"):
            if isinstance(r.get(k), str) and r[k].strip():
                return r[k]
        if r.get("error"):
            return f"JARVIS error: {r['error']}"
    return json.dumps(r)[:300]


def needs_yes(r, text):
    keys = ("needs_yes", "need_yes", "confirm", "needs_confirm", "awaiting_yes", "pending_yes")
    return (isinstance(r, dict) and any(r.get(k) for k in keys)) or bool(ASK_YES.search(text))


def speakable(text, limit=350):
    t = re.sub(r"```.*?```", " (code is on screen) ", text, flags=re.S)
    t = re.sub(r"https?://\S+", "a link", t)
    t = re.sub(r"[*_#`>|]+", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    if len(t) <= limit:
        return t
    cut = t[:limit]
    end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
    return (cut[: end + 1] if end > 80 else cut.rsplit(" ", 1)[0]) + " The rest is on screen."


def is_local(name):
    n = name.lower()
    return any(w in n for w in LOCAL_BACKENDS)


def pick_backend(want, names):
    """Spoken backend wish -> one of JARVIS's backend names, or None. Never guesses between two."""
    w = want.lower().strip()
    names = [str(n) for n in names]
    if w in LOCAL_WORDS:
        real = [n for n in names if is_local(n) and n.lower() != "mock"]
        return real[0] if real else None
    if w in CLOUD_WORDS:
        cloud = [n for n in names if not is_local(n) and n.lower() != "harness"]
        for p in CLOUD_PREFER:
            hit = [n for n in cloud if p in n.lower()]
            if hit:
                return hit[0]
        return cloud[0] if len(cloud) == 1 else None
    exact = [n for n in names if n.lower() == w or n.lower().replace("_", " ").replace("-", " ") == w]
    if exact:
        return exact[0]
    part = [n for n in names if w in n.lower() or n.lower() in w]
    return part[0] if len(part) == 1 else None


class Jarvis:
    """Talks to JARVIS on 5055 the same way the web page does (X-Jarvis: 1)."""

    def __init__(self, base="http://127.0.0.1:5055", timeout=120):
        self.base, self.timeout = base.rstrip("/"), timeout

    def _call(self, path, body=None, timeout=None):
        req = urllib.request.Request(self.base + path, data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "X-Jarvis": "1"})
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as r:  # nosec B310 - local JARVIS
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                return json.loads(e.read() or b"{}") | {"status": e.code}
            except ValueError:
                return {"error": f"HTTP {e.code}", "status": e.code}
        except (OSError, ValueError) as e:
            return {"error": f"can't reach JARVIS ({e.__class__.__name__})", "down": True}

    def chat(self, message, context=None):
        return self._call("/api/chat", {"message": message, "context": context or {}})

    def state(self):
        return self._call("/api/state", None, timeout=5)

    def set_backend(self, name):
        return self._call("/api/backend", {"name": name}, timeout=15)

    def hud_cmd(self, gesture):
        return self._call("/hud/cmd", {"gesture": gesture}, timeout=200)

    def target(self):
        r = self._call("/voice/target", timeout=1.5)
        return r if r.get("id") else None


class Brain:
    def __init__(self, cfg, jarvis, say, now=time.time, log=lambda *a, **k: None):
        self.cfg, self.jarvis, self.say, self.now, self.log = cfg, jarvis, say, now, log
        self.pending, self.heard, self.reply, self.lock = None, "", "", threading.RLock()

    # ---- state for the HUD
    def view(self):
        with self.lock:
            p = self.pending if self.pending and self.pending["until"] > self.now() else None
            return {"heard": self.heard, "reply": self.reply, "pending": p and {"question": p["question"]}}

    def _ask(self, question, action):
        ask = {"question": question, "action": action, "until": self.now() + self.cfg["confirm_s"]}
        self.pending = ask
        self.log("ask", question=question, action=action)
        self.say(question)
        if self.pending is ask:  # the answer window starts once the question has been heard, not before
            ask["until"] = self.now() + self.cfg["confirm_s"]
        return {"asked": question}

    def _target(self):
        t = self.jarvis.target()
        return t if t and t.get("age_s", 99) <= self.cfg["point"]["fresh_s"] else None

    # ---- one spoken sentence
    def hear(self, raw):
        text = clean(raw)
        with self.lock:
            self.heard = text
            if not text:
                self.say("I didn't catch that.")
                return {"empty": True}
            live = self.pending if self.pending and self.pending["until"] > self.now() else None
            self.pending = None
            if live and has_word(text, self.cfg["no_words"]):
                self.say("Cancelled.")
                return {"cancelled": True}
            if live and has_word(text, self.cfg["yes_words"]):
                return self.run(live["action"])
            if STATUS.match(text):
                return self._status()
            m = SWITCH.match(text)
            if m and not DEICTIC.search(text):
                done = self._switch(m.group(1))
                if done is not None:
                    return done   # else not a backend name ("change to dark mode"): JARVIS gets it as a chat
            target = self._target() if DEICTIC.search(text) or LOCAL.match(text) else None
            if LOCAL.match(text):
                if not target:
                    self.say("Point at a panel, then say it again.")
                    return {"need_point": True}
                if target.get("kind") == "cmd":
                    return self._ask(f"Run {target['label']}? Say yes, or thumbs up.",
                                     {"type": "hud", "gesture": target["id"], "label": target["label"]})
            msg, ctx = text, {"source": "voice"}
            if target:
                msg = DEICTIC.sub(f'"{target["label"]}"', text, count=1) + f' [HUD: pointing at "{target["label"]}"]'
                ctx["target"] = {k: target.get(k) for k in ("id", "label", "kind")}
            action = {"type": "chat", "message": msg, "context": ctx}
            risky = has_risky(text, self.cfg["risky"])
            if risky:
                what = f'{risky} {target["label"]}' if target else text
                return self._ask(f"{what[:1].upper()}{what[1:]}? Say yes, or thumbs up.", action)
            return self.run(action)

    def _status(self):
        st = self.jarvis.state()
        if st.get("down") or st.get("error"):
            self.say("I can't reach JARVIS on port 5055.")
            return {"status": st}
        cur, names = st.get("backend", "?"), st.get("backends") or []
        where = "on this PC" if is_local(str(cur)) else "in the cloud"
        self.say(f"I'm on {cur}, {where}. I also have: {', '.join(n for n in names if n != cur) or 'nothing else'}.")
        return {"status": {"backend": cur, "backends": names}}

    def _switch(self, want):
        st = self.jarvis.state()
        if st.get("down") or st.get("error"):
            if want.lower().strip() not in LOCAL_WORDS + CLOUD_WORDS:
                return None   # let the normal chat path say JARVIS is down
            self.say("I can't reach JARVIS on port 5055.")
            return {"switch": None, "result": st}
        names, cur = st.get("backends") or [], st.get("backend")
        name = pick_backend(want, names)
        if not name:
            if want.lower().strip() not in LOCAL_WORDS + CLOUD_WORDS:
                return None
            self.say(f"I don't have a {want} backend. I have: {', '.join(map(str, names)) or 'none'}.")
            return {"switch": None, "want": want, "backends": names}
        if name == cur:
            self.say(f"Already on {name}.")
            return {"switch": name, "already": True}
        action = {"type": "backend", "name": name}
        if not is_local(name):
            return self._ask(f"Switch to {name}? Your prompts will go to the cloud. Say yes, or thumbs up.", action)
        return self.run(action)

    def answer(self, raw):
        """Follow-up heard with no wake word: only yes or no counts. Anything else is ignored, never sent."""
        text = clean(raw)
        with self.lock:
            live = self.pending if self.pending and self.pending["until"] > self.now() else None
            if not live:
                return {"ignored": text}
            if has_word(text, self.cfg["no_words"]):
                self.pending = None
                self.say("Cancelled.")
                return {"cancelled": True}
            if has_word(text, self.cfg["yes_words"]):
                self.pending = None
                return self.run(live["action"])
        self.log("ignored", text=text)
        return {"ignored": text}

    def confirm(self, yes):
        with self.lock:
            live = self.pending if self.pending and self.pending["until"] > self.now() else None
            self.pending = None
        if not live:
            return {"error": "nothing waiting for YES"}
        if not yes:
            self.say("Cancelled.")
            return {"cancelled": True}
        return self.run(live["action"])

    def run(self, action):
        self.log("run", action=action)
        if action["type"] == "backend":
            r = self.jarvis.set_backend(action["name"])
            ok = r.get("backend") == action["name"]
            self.reply = f"backend: {r.get('backend') or r.get('error')}"
            self.say(f"Switched to {action['name']}." if ok else f"That didn't switch. {r.get('error') or ''}".strip())
            return {"ran": action, "result": r}
        if action["type"] == "hud":
            r = self.jarvis.hud_cmd(action["gesture"])
            text = r.get("output") or r.get("error") or "done"
            self.reply = text
            self.say(speakable(f"{action['label']}: {text}" if r.get("output") else f"That didn't run. {text}"))
            return {"ran": action, "result": r}
        r = self.jarvis.chat(action["message"], action.get("context"))
        text = reply_text(r)
        self.reply = text
        if isinstance(r, dict) and r.get("down"):
            self.say("I can't reach JARVIS on port 5055.")
            return {"ran": action, "result": r}
        ask = None
        if needs_yes(r, text):
            ask = {"question": text, "action": {"type": "chat", "message": "YES", "context": {"source": "voice"}},
                   "until": self.now() + self.cfg["confirm_s"]}
            self.pending = ask
        self.say(speakable(text))
        if ask is not None and self.pending is ask:  # window starts after JARVIS's question is spoken
            ask["until"] = self.now() + self.cfg["confirm_s"]
        return {"ran": action, "result": r}
