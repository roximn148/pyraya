# ******************************************************************************
# Copyright (c) 2026, RoXimn. All rights reserved.
# ******************************************************************************
"""Run the PyRaya demo with ``python -m pyraya``.

Importing :mod:`pyraya` never loads this module; it executes only when the
package is run as a script, and delegates to the package entry point, which
imports the private demo module lazily.
"""

from pyraya import main

if __name__ == "__main__":
    main()
