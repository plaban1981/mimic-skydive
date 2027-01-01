# Tern, lessons 1 to 3: design

Approved 31 Dec 2026: grow Tern in lessons. Each lesson adds one idea and one ability, behind the
same loop (recall, observe, plan, gate, approve, act, verify).

## What changes

| Piece | Job |
|---|---|
| `tern/listen.py` | Lesson 1. Wake word on this PC, spoken approval. |
| `tern/web.py` | Lesson 2. Tern's own Chrome window: read a page as a list, act on it. |
| `tern/files.py` | Lesson 3. Folders and files inside the user's own folders only. |
| `tern/hands.py` | Sends each step to the desktop, the browser or the file tool, and picks which screen is read. |

The agent graph stays. `perform()` may now return a `Result` (what was measured), which `verify` uses
instead of comparing screens. A tool that cannot prove its effect says "unproven".

## Rules that must hold

- Only audio that began with the wake word, or was spoken in the short follow-up window after a reply,
  may leave the PC.
- Silence, noise or anything but a clear "yes" means no.
- A draft is never sent. Send, delete and buy still ask.
- A recipient that the user did not say is left blank.
- Web addresses are http or https only. An unexpected address carrying data goes to the judge model.
- File actions stay inside Desktop, Documents, Downloads, Pictures, Music and Videos. No shell.

## Not in these lessons

Pinecone, model choice beyond an always-smart switch, tabs, screenshots, tray app, parallel tasks,
terminal, video editor, camera, cloud sync, tracing (lessons 4 to 7).
