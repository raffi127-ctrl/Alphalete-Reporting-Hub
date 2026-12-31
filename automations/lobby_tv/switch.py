"""The lobby TV's on / off / auto / status, for `lucy rerun lobby_tv_off` and friends.

Its own file on purpose: the player (automations.lobby_tv.run) never stops running, and a
Lucy won't start a second copy of a file that's already running, so those four were refused
every time (12/31). This only writes down the choice; the player picks it up in seconds.
"""
import sys

from automations.lobby_tv.run import main

if __name__ == "__main__":
    sys.exit(main())
