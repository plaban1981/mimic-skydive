"""Tern: a small, verifiable computer-use agent for Windows, powered by OpenRouter."""
__version__ = "0.1.0"

import os as _os

# The maths library under numpy reserves memory for every processor. Tern's sound handling needs one, and on a
# busy PC the extra ones ended in "OpenBLAS error: Memory allocation still failed". Must run before numpy loads.
if "OPENBLAS_NUM_THREADS" not in _os.environ:
    _os.environ["OPENBLAS_NUM_THREADS"] = "1"
    _os.environ["TERN_SET_OPENBLAS"] = "1"  # so that your own scripts do not inherit the limit
