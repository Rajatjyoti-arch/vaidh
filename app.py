"""Start the app: .venv/bin/python app.py [port]   then open http://localhost:8501"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
import uvicorn  # noqa: E402

from vaidh.web import app  # noqa: E402

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]) if len(sys.argv) > 1 else 8501, log_level="warning")
