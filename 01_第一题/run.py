"""Extract PDF evidence and assemble the supplied case contract."""
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent / "scripts"))
    from compat_case import main

    raise SystemExit(main())
