# Tern, lessons 1 to 3

Run every command from the `tern` folder. Do the lessons in order: try it, read the code, then do the exercise.

## The one idea behind all of it

A model only **proposes**. Code decides, acts and checks.

```
recall -> observe -> plan -> gate -> approve -> act -> verify
(skill or    (read the   (model:   (rules,   (you)    (do it)  (did it
 instant)     screen)     up to 5)  judge)                      happen?)
```

A new ability is always four things: an **action** the model can name, a **tool** that does it,
a **safety rule**, and a **check** that it worked. Lessons 2 and 3 each add all four.

---

## Lesson 1: voice

### Try it
```powershell
.\.venv\Scripts\python.exe -m tern --handsfree
```
Say:
1. "Hey Tern, mute"
2. "Hey Tern", wait for "Yes?", then "turn the volume up"
3. "Hey Tern, stop listening"

For 10 seconds after each reply you can speak without "Hey Tern". In that window what you say is sent for
transcription, so set `TERN_FOLLOWUP_SECONDS=0` if others are talking near you.

If it does not respond, run `python -m tern --mic-test`: it shows what this PC heard, and sends nothing.

### How it works (`tern/listen.py`)
| Step | Code | Why |
|---|---|---|
| Cut the sound into sentences | `Utterances.feed` | Loud starts a sentence, 0.8 s of quiet ends it |
| Turn a sentence into text, on this PC | `Ears.local_text` | Free and private |
| Was it for Tern? | `split_wake` | Anything else is thrown away, unprinted |
| Better transcript of a command | `HandsFree._words` | Only now does audio go to OpenRouter |
| Spoken approval | `HandsFree.approve`, `is_yes` | Silence, noise or "maybe" means **no** |
| "Hey Tern, stop" while working | `StopWatcher` | A second listener runs during the task |

`graph.py` pauses `TERN_PAUSE_SECONDS` (1.5) after announcing each action, so "stop" can land **before** it.
It cannot undo an action that already happened, and a stop during a model call takes effect after it.
The mouse in the top-left corner of the screen also stops it.

### Exercise
Add your own yes-word to `_YES`, then add a test line to `test_only_a_clear_yes`. Why is "okay" not a yes?

---

## Lesson 2: the browser

### Try it
1. "Hey Tern, open GitHub". A new Chrome window opens. It is Tern's own, separate from your normal Chrome.
2. **Sign in by hand, once**, to GitHub and to Gmail in that window. Tern never types passwords.
3. "Hey Tern, open python.org"
4. "Hey Tern, draft an email to sam at example dot com saying I will be ten minutes late"

The draft appears filled in. Nothing is sent. If you then say "send it", Tern asks you out loud first.

### Three browser modes
| `.env` | Signed in? | What Tern can do |
|---|---|---|
| `TERN_BROWSER=chrome` | Yes, your everyday Chrome | Reads and clicks inside the page. Needs the extension below |
| `TERN_BROWSER=mine` | Yes, your everyday browser | Works from outside, through Windows: fewer actions are provable |
| `TERN_BROWSER=tern` | Only after you sign in there once | Inside the page, in a separate window |

### Set up `chrome` mode (once)
1. Run `.\.venv\Scripts\python.exe -m tern --handsfree` once, so that `chrome-extension\token.js` is created.
2. In Chrome, open `chrome://extensions` and turn on **Developer mode** (top right).
3. Click **Load unpacked** and choose `C:\Users\nayak\Documents\openai_skydive\tern\chrome-extension`.
4. Start Tern again. It prints `Connected to your Chrome.`

Load it in one Chrome profile only. While Tern is reading or clicking, Chrome shows a bar saying that
"Tern Bridge" is debugging the browser; that is expected, and pressing Cancel on it stops Tern.

**What you are granting.** The extension can act on any tab of that profile, including mail and banking.
Your blocked list applies, send/delete/buy and "Allow/Authorize" buttons ask first, and passwords are
never typed. To keep automated work apart, use a separate Chrome profile for it. To remove the access,
remove the extension.

**How it works.** `tern/bridge.py` listens on `127.0.0.1:47831`. The extension connects, and both sides
prove they know the secret in `token.js` before anything happens. It can list the active tab, open a tab,
and send four page commands (read, click, key, text). It has no way to read cookies or saved passwords.

**Signing in.** Tern may click "Log in" or "Continue with Google". If a password, code or CAPTCHA is
asked for, that part is yours.

### Commands with no model call, and stopping
`scroll down`, `scroll up`, `next tab`, `previous tab`, `new tab`, `close this tab` (asks first),
`zoom in`, `zoom out`, `go back`, and `again` to repeat. Press **Esc twice** within a second to stop a task.

**Where the ideas came from.** The bridge: the Vani voice agent. Instant commands and Esc twice:
[Freefall](https://github.com/walidboulanouar/freefall), an open-source Skydive-like agent.

### How it works (`tern/web.py`)
| Piece | What it does |
|---|---|
| `_SNAPSHOT_JS` | Turns the page into a short numbered list, the same shape as a Windows screen |
| `to_url` | Only `http` and `https`: `file:` and `javascript:` are refused |
| `draft_url` | Gmail's compose address, so a draft needs no clicking |
| `OnOneThread` | Playwright works only on the thread that started it |
| `hands.py` | Chooses the browser or the desktop as "the screen" |

**Why the address gate matters** (`safety._web_address`): a web page can contain text that tells a model to
visit `evil.example/?data=your-notes`. An address you did not name is reviewed by a second model that never
sees the page.

**Why the recipient rule matters** (`safety.said`): if you did not say an address, the draft's "To" stays empty.

### Teacher mode (it circles, you click)
```powershell
.\.venv\Scripts\python.exe -m tern --teach --web
```
Open a page in Tern's window first, then ask, for example, "where do I create a new repository".

### Exercise
Add your favourite site to `SITES`. Say "open ..." and check that the run reports 0 model calls.

---

## Lesson 3: folders and files

### Try it
1. "Hey Tern, create a folder called Tern practice"
2. "Hey Tern, create a folder called reports in documents"
3. Copy a few files you do not care about into Downloads, then "Hey Tern, sort my downloads folder".
   Listen to the preview and answer yes or no.
4. "Hey Tern, undo the sort"

**Sorting moves real files.** It moves only loose files of known kinds, never folders or shortcuts,
never overwrites, and remembers the last sort only.

### How it works (`tern/files.py`)
There is no shell. `resolve` refuses any path outside Desktop, Documents, Downloads, Pictures, Music and
Videos (your OneDrive ones, if Windows moved them). `make_folder` reports *unverified* when the folder
already existed, because it did not create anything.

### Exercise
Ask Tern to "create a folder called CON". Find the line that refused it. What is `CON` on Windows?

---

## Explaining a folder in a Word document
"Hey Tern, analyse the loop engineering folder and write an illustrated Word document about it."

Tern asks first, because text from your files goes to the model provider. `tern/report.py` then reads up to
25 files (README first, then documents, then code; 45,000 characters in all), hides anything that looks like
a key, asks the model for sections and diagram box names, draws the diagrams itself and saves the document in
your Documents folder. Larger folders are only partly read: the document lists the files it used.
One run cost about $0.08.

## The Tern Orb

Hands-free mode shows a glass orb at the top of the screen. Drag it to move it; `--no-orb` turns it off.

| Orb | Meaning | Under it |
|---|---|---|
| small teal | waiting for "Hey Tern" | nothing |
| teal with rings | listening | your words, as you speak |
| violet, fast | working | your request and the current step, with a stop button |
| amber | needs your OK | the question, with Yes and No buttons |
| coral | speaking | Tern's reply |

The words shown while you speak are a rough version made on this PC by the small English model, so for
Hindi they will look wrong until the accurate transcript replaces them. Before "Hey Tern" no words are shown.

**Language.** Tern answers in the language you ask in. To force one, set `TERN_REPLY_LANGUAGE=English`.
The yes/no question before a risky action stays in English; say "yes" or "haan", or click the button.

**How it works.** `tern/orb.py` starts `tern/orb_window.py` as a separate program and sends it one JSON
line per change. If the window fails, Tern carries on without it.

## Which model does what

| Job | Model | Where |
|---|---|---|
| Planning (and writing your drafts) | `anthropic/claude-sonnet-5.5` (your `.env`) | OpenRouter |
| Second opinion on risky actions | `anthropic/claude-haiku-5.5` | OpenRouter |
| Transcribing a command | `mistralai/voxtral-mini-transcribe-3-1` | OpenRouter |
| Spoken replies | `inworld/inworld-tts-2-flash` | OpenRouter |
| Wake word, yes, no, stop | Whisper `tiny.en` | your PC, free |
| "open ...", "create a folder ...", volume, sort | no model | your PC |

Measured on 31 Dec 2026, one short email draft: Astra about **$0.012**, the fast model about **$0.0002**.
Real web pages are longer and cost more. Limits are $0.10 per task and $1.00 per day.
To spend less, set `TERN_PLANNER=auto`: Astra is then used only after a failure.

## The reality check, applied

| Finding about Skydive | In Tern |
|---|---|
| Teacher mode works well | `--teach`, and `--teach --web` circles the element |
| Sorting a messy folder works well | `sort_folder`, with preview, approval and undo |
| Bills into an Excel sheet | **Not built.** Planned for a later lesson |
| Hindi and Hinglish | Commands are transcribed in the cloud, which may understand them. **Untested.** Wake word and instant commands are English |
| Acts too fast to correct | Announces, pauses, listens for "stop" |
| CAPTCHAs and logins | Left to you; a "not a robot" box is never clicked |
| Pixel-precise design, video editing | Not attempted: Tern reads names of elements, not pixels |
| Listening costs money | Silence costs nothing: audio stays local until the wake word |
| Cannot exclude a bank or chat app | `TERN_BLOCKED_WINDOWS` |
| Prompt injection gets through sometimes | It can here too. Gates reduce the risk, they do not remove it |

The reviewer's habits are good ones: start with simple tasks, watch the screen, keep important work away
from it, and close the Tern browser when you are done.

## Know before you use it
- While Tern's Chrome window is open, other programs on this PC could control it through its local port.
- On a Gmail or GitHub page, the visible text (subjects, senders, repository names) is sent to the model.
- After a web task, Tern keeps reading its browser until you open an app.
- A link on a page can lead anywhere; only addresses the model types are gated.
- "stop listening" has no screen button: Ctrl+C also quits.

## Next
4. Models and budgets  5. Memory with Pinecone  6. Desktop apps, screenshots, several tasks, tray app
7. Terminal, page programs, spreadsheets, video editor, camera, sync, tracing
