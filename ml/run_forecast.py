"""Wrapper used by J6: runs score_forecast.py and keeps its output and errors in a log file."""
import contextlib
import io
import runpy
import sys
import tempfile
import traceback
from datetime import datetime
from pathlib import Path

ML_DIR = Path(r"C:\RideCast\ml")
sys.path.insert(0, str(ML_DIR))  # so the script can import ridecast_db / ridecast_features

buf = io.StringIO()
code = 0
with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
    try:
        runpy.run_path(str(ML_DIR / "score_forecast.py"), run_name="__main__")
    except SystemExit as e:
        if e.code not in (None, 0):
            print(f"SystemExit: {e.code}")
            code = 1
    except Exception:
        traceback.print_exc()
        code = 1

text = f"{datetime.now():%Y-%m-%d %H:%M:%S}  exit={code}\n{buf.getvalue()}"
try:
    (ML_DIR / "score_forecast_last.log").write_text(text, encoding="utf-8")
except OSError:  # no write permission: fall back to the temp folder
    Path(tempfile.gettempdir(), "score_forecast_last.log").write_text(text, encoding="utf-8")

print(text)
sys.exit(code)