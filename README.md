# Tern

A small, verifiable computer-use agent for Windows that needs only an OpenRouter key.
It is a learning project: read the tutorial one folder up (`Skydive_Tutorial.html` / `.docx`).

```powershell
powershell -ExecutionPolicy Bypass -File setup.ps1
.\.venv\Scripts\python.exe -m tern --demo          # no key, pretend desktop
.\.venv\Scripts\python.exe lessons\05_real_window_no_key.py   # no key, real practice window
.\.venv\Scripts\python.exe -m tern --read          # no key, what Tern sees in the front window
# add your key to .env, then:
.\.venv\Scripts\python.exe -m tern --teach         # points at the next step, never acts: start here
.\.venv\Scripts\python.exe -m tern                 # type commands
.\.venv\Scripts\python.exe -m tern --voice         # push-to-talk
.\.venv\Scripts\python.exe -m tern --speak         # type, and hear the replies
```

Stop it: move the mouse to the top-left corner of the screen (checked before each action), or Ctrl+C.

## Hands-free, browser and folders

```powershell
.\.venv\Scripts\python.exe -m tern --handsfree     # "Hey Tern, open GitHub" (or "Hey Computer, ...")
```
Step-by-step guide: [docs/lessons-1-3.md](docs/lessons-1-3.md). Needs Google Chrome.
To let Tern work inside your own Chrome with your sign-ins, load `chrome-extension/` once (see the guide).
Press Esc twice to stop a task. An orb at the top of the screen shows what Tern hears and does (`--no-orb` hides it).

## Know before you use it on real work
- The screen text of the front window is sent to the model provider, except for blocked windows.
- Windows 11 Notepad can reopen old tabs; Tern may then type into an old document. Start with an empty one.
- Guide mode (`--teach`) points at the next step and stops; it never clicks, types or opens anything.
- `open calculator`, `press ctrl+s` and `type "text"` run without a model call, through the same safety gate.
- Learned skills are saved in plain text in `data/skills.json`, including typed text.
- The safety gate lowers risk; it does not remove it. Watch it while it works.

## Spoken replies

`--voice` and `--speak` read replies with a natural OpenRouter voice. The reply text is sent to OpenRouter and billed
per character (about $0.0015 for 100 characters at the default). It is not a live, interruptible conversation.
Settings in `.env`: `TERN_TTS_MODEL` (default `inworld/inworld-tts-2-flash`, or `windows` for the free offline
voice), `TERN_TTS_VOICE` (default `Ashley`) and `TERN_TTS_USD_PER_MILLION` (change it with the model).
