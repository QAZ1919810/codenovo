"""Enable `python -m codenovo...` as the CLI entrypoint."""

import sys

from codenovo.cli import main

if __name__ == "__main__":
    sys.exit(main())
