# %USERPROFILE%\AISuite\jarvis2\add_voice.py
"""Adds voice + pointing (/voice/) to JARVIS's app.py. Two lines, inserted just above `def main():`.
Asks first. Keeps the old file as app.py.voice.bak. Safe to run twice (does nothing the 2nd time).

python add_voice.py            patch app.py next to this file (asks y/n)
python add_voice.py --yes      patch without asking
python add_voice.py --check    only say whether app.py has voice
python add_voice.py --undo     put app.py.voice.bak back (asks y/n)
"""
import shutil
import sys
from pathlib import Path

MARK = "# VOICE"
LINES = [
    "from voice_bridge import make_voice_blueprint  # VOICE\n",
    'app.register_blueprint(make_voice_blueprint(guard=globals().get("guard")))  # VOICE\n',
    "\n",
    "\n",
]


def patched(text):
    return "make_voice_blueprint" in text


def patch_text(text):
    """Return the new app.py text, or raise ValueError if there's no safe place to insert."""
    if patched(text):
        return text
    if "Flask(" not in text or "app = Flask(" not in text:
        raise ValueError("app.py doesn't look like JARVIS (no `app = Flask(`)")
    lines = text.splitlines(keepends=True)
    for anchor in ("def main(", 'if __name__ == "__main__"', "if __name__ == '__main__'"):
        for i, ln in enumerate(lines):
            if ln.startswith(anchor):
                return "".join(lines[:i] + LINES + lines[i:])
    raise ValueError("no `def main():` or `if __name__ == \"__main__\":` line to insert above")


def ask(q):
    try:
        return input(q + " (y/n): ").strip().lower() == "y"
    except EOFError:
        return False


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    here = Path(__file__).resolve().parent
    app, bak = here / "app.py", here / "app.py.voice.bak"
    if not app.is_file():
        print(f"no app.py in {here}. Put this file in your JARVIS folder.")
        return 2
    text = app.read_text(encoding="utf-8")
    if "--check" in argv:
        print("voice in app.py:", "yes" if patched(text) else "no")
        return 0
    if "--undo" in argv:
        if not bak.is_file():
            print("no app.py.voice.bak to restore")
            return 2
        if ask(f"Replace {app} with {bak}?"):
            shutil.copy2(bak, app)
            print("restored app.py from app.py.voice.bak")
        return 0
    if patched(text):
        print("app.py already has voice. Nothing to do.")
        return 0
    try:
        new = patch_text(text)
    except ValueError as e:
        print("can't patch:", e)
        return 2
    print("Will add these 2 lines to", app, "just above `def main():`")
    for ln in LINES[:2]:
        print("   ", ln.rstrip())
    if "--yes" not in argv and not ask("Change app.py? Old copy kept as app.py.voice.bak"):
        print("left app.py as it was")
        return 1
    if bak.exists() and "--yes" not in argv and not ask(f"{bak.name} exists. Overwrite it?"):
        print("left app.py as it was")
        return 1
    shutil.copy2(app, bak)
    app.write_text(new, encoding="utf-8")
    print("done. Restart JARVIS, then run: python voice_server.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
