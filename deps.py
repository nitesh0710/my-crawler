"""Clear error for missing packages instead of a traceback."""
import importlib, sys

PIP_NAME = {"bs4": "beautifulsoup4", "dns": "dnspython"}


def require(*modules):
    missing = []
    for m in modules:
        try:
            importlib.import_module(m)
        except ImportError:
            missing.append(PIP_NAME.get(m, m))
    if missing:
        print(f"ERROR: missing Python package(s): {', '.join(missing)}\n"
              f"Install them with:  .venv\\Scripts\\python.exe -m pip install -r requirements.txt",
              file=sys.stderr)
        sys.exit(3)


def fail(msg, code=2):
    print("ERROR: " + msg, file=sys.stderr)
    sys.exit(code)
