# Lets `python3 -m unittest` (run from the repo root) import src/picrawler_app.
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
