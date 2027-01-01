"""Runs one script in its own console window, shows any error, and keeps the window open. Stands alone."""
import os
import runpy
import sys
import traceback

path = os.path.abspath(sys.argv[1])
report = sys.argv[2] if len(sys.argv) > 2 else ""
if report:
    os.makedirs(os.path.dirname(report), exist_ok=True)
    if os.path.exists(report):
        os.remove(report)  # only the latest run counts
sys.argv = [path]
sys.path[0] = os.path.dirname(path)  # the script sees its own folder, not Tern's
try:
    runpy.run_path(path, run_name="__main__")
except SystemExit as stop:
    print(f"(the script exited: {stop.code})")
except BaseException as error:  # a mistake in the script, Ctrl+C included, must stay readable
    traceback.print_exc()
    if report and not isinstance(error, KeyboardInterrupt):  # kept so that you can ask Tern to fix it
        with open(report, "w", encoding="utf-8") as out:
            out.write(traceback.format_exc()[-3000:])
sys.stderr.flush()
try:
    input("\n--- finished. Press Enter to close ---")
except (EOFError, KeyboardInterrupt):
    pass
