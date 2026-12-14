"""Keep the game's crash reports by hand: the same watcher the launcher starts with the game.

    python tools\\crash_catcher.py [game folder]   watch until Ctrl+C (default E:\\Tanki)
    python tools\\crash_catcher.py some.dmp        only read a dump

The code is launcher/crash_watch.py; copies go to <game>\\crash_dumps\\.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'launcher'))
import crash_watch  # noqa: E402

if __name__ == '__main__':
    crash_watch.main(sys.argv[1:] or [r'E:\Tanki'])
