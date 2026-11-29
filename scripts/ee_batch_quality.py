"""Run consecutive Riigi Teataja redaction comparisons through the LawVM CLI."""

import sys

from lawvm.tools.cli import main

if __name__ == "__main__":
    sys.argv.insert(1, "ee-chain-quality")
    main()
