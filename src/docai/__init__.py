"""
A document front end for the reconciliation engine: a bank-statement PDF in,
the engine's bank rows out.

The engine's modules are flat files in src/ (core, matcher), so src/ is put on
the path here once rather than in every module of the package.
"""

import sys
from pathlib import Path

_SRC = str(Path(__file__).resolve().parents[1])
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)
