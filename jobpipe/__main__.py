"""`python -m jobpipe` starts the app. Also the packaged build's entry script."""
import sys

from jobpipe.launcher import main

sys.exit(main())
