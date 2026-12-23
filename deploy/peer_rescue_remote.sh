#!/bin/bash
# THE ONLY THING A PEER LUCY MAY RUN ON THIS MACHINE.
#
# Each Lucy trusts the other Lucys' "peer" keys (~/.ssh/lucy_peer, installed by
# `lucy peer_keys_sync`), but every one of those lines in authorized_keys is
# pinned to this script with `command=` + `restrict`: sshd ignores whatever the
# peer typed and runs this instead, handing the request over in
# $SSH_ORIGINAL_COMMAND. No shell, no files, no forwarding -- three verbs:
#
#   status  read-only: uptime, who is at the screen, the queue agents, whether
#           auto-login + passwordless reboot are set up, the top processes.
#   kick    pull the code, then restart this box's Mini Control queue readers
#           (main, read, text lanes). NEVER the day-orchestrator: kicking that on
#           a day with no state file replays the whole 4am batch and re-posts
#           every report it already sent (feedback_never_blanket_rerun).
#   reboot  restart the Mac: passwordless `sudo shutdown -r`, else a System
#           Events restart. It auto-logs-in and its LaunchAgents come back; the
#           4am orchestrator has no RunAtLoad, so a reboot replays nothing.
#   disk    read-only: free space and the biggest folders in this user's home.
#           Over SSH it can read folders macOS hides from the queue's
#           background jobs (Downloads, Messages, Trash...) when Remote Login
#           has "Allow full disk access for remote users" on. Added 2026-12-11:
#           Lucy 4's queue could read 53 GB of its 156 GB data volume.
#   messages30  set Messages to keep texts and pictures 30 days instead of
#           forever (Megan, 2026-12-11). Messages' own setting
#           (com.apple.MobileSMS KeepMessageForDays), so Messages itself
#           removes what's older. Only over SSH: the queue's background jobs
#           can't touch Messages' settings. Lucy 4 had 77 GB in Messages,
#           Lucy 2 40 GB -- what filled Lucy 4's disk on 12/11.
#   oldpictures  DELETE the pictures Messages kept more than 30 days
#           (Megan, 2026-12-11, "Delete them now": the 30-day setting alone
#           freed nothing, even after a Messages restart). Only regular files
#           inside ~/Library/Messages/Attachments whose copy there was made
#           AND last changed over 30 days ago -- never a text, never chat.db.
#           Old texts show a missing-picture icon after. Cannot be undone.
#
# WHY (2026-12-11): Lucy 4 stopped at 02:27 and sat frozen until a person
# restarted it at 09:42 -- its whole 4am batch missed. It was on the office
# network the whole time with :22 open, but no other Lucy had a key it would
# accept, and the laptop was off-site. See automations/day_orchestrator/peer_rescue.py.
#
#   google-login        replace this Lucy's DEAD Google logins with working ones
#           sent on stdin (Megan, 2026-12-23: the shared account was cut and
#           five Lucys lost the queue itself). Never replaces a working one.
#   google-login-check  read-only: which of them work. Never shows a login.
set -u
cd "$(dirname "$0")/.." || exit 1
verb="$(printf '%s' "${SSH_ORIGINAL_COMMAND:-status}" | awk '{print $1}')"
uid="$(id -u)"

status() {
    echo "host: $(scutil --get LocalHostName 2>/dev/null) · user: $(whoami)"
    echo "up: $(uptime | sed 's/^ *//')"
    console="$(stat -f %Su /dev/console 2>/dev/null)"
    echo "at the screen: ${console:-nobody}"
    if launchctl print "gui/$uid" >/dev/null 2>&1; then
        echo "login session: yes"
    else
        echo "login session: NO -- nothing of ours can run until it reboots into auto-login or someone logs in"
    fi
    # `launchctl list` over SSH shows the SSH session's own domain, not the
    # logged-in user's -- ask the gui domain for each agent by name.
    for a in mini-control mini-control-read mini-control-text day-orchestrator; do
        st="$(launchctl print "gui/$uid/com.alphalete.$a" 2>/dev/null \
              | awk -F'= ' '/^[[:space:]]*state = /{print $2; exit}')"
        echo "$a: ${st:-not loaded}"
    done
    al="$(defaults read /Library/Preferences/com.apple.loginwindow autoLoginUser 2>/dev/null)"
    echo "auto-login: ${al:-OFF}"
    if sudo -n -l /sbin/shutdown >/dev/null 2>&1; then
        echo "reboot rights: yes"
    else
        echo "reboot rights: NO (no passwordless sudo for /sbin/shutdown)"
    fi
    echo "--- top cpu ---"
    ps -Ao pid,%cpu,%mem,etime,ucomm -r | head -5
}

case "$verb" in
    status)
        status
        ;;
    kick)
        # Pull first: a queue that died on broken code can't take the `update`
        # that carries the fix, and a kick alone relaunches the same code.
        # --ff-only never merges or discards; a 60s alarm so a hung network
        # can't hold the rescue.
        if perl -e 'alarm 60; exec @ARGV' git pull --ff-only -q >/dev/null 2>&1; then
            echo "pulled: $(git log --oneline -1)"
        else
            echo "pull skipped"
        fi
        main_ok=0
        for lane in mini-control mini-control-read mini-control-text; do
            if launchctl kickstart -k "gui/$uid/com.alphalete.$lane" >/dev/null 2>&1; then
                echo "restarted: $lane"
                [ "$lane" = mini-control ] && main_ok=1
            else
                echo "could not restart: $lane"
            fi
        done
        if [ "$main_ok" = 1 ]; then
            echo "KICKED"
        else
            echo "KICK FAILED: the main queue agent would not restart (is anyone logged in? see 'login session' below)"
        fi
        status
        ;;
    reboot)
        status
        # Only the clean way. A System Events restart from an SSH session
        # raises a permission dialog on the box's screen that nobody is there
        # to click, so it is not tried -- say what is missing instead.
        # Without auto-login a reboot strands the box at the login screen --
        # nothing of ours runs until someone types the password, which is
        # worse than the freeze we came to fix (Lucy 1 + 2, 2026-12-11).
        if [ -z "$(defaults read /Library/Preferences/com.apple.loginwindow autoLoginUser 2>/dev/null)" ]; then
            echo "CAN'T REBOOT SAFELY: auto-login is off here, so it would stop at the login screen until someone types the password. Use kick instead, or turn on auto-login at the machine first."
            exit 3
        fi
        if ! sudo -n -l /sbin/shutdown >/dev/null 2>&1; then
            echo "CAN'T REBOOT: no passwordless sudo for /sbin/shutdown here (one-time setup: deploy/setup_lucy_machine.sh step 'lucy-nopasswd')"
            exit 3
        fi
        # Detached + output closed, so this SSH session returns before the box
        # goes down and the peer can write its result.
        nohup /bin/sh -c 'sleep 3; sudo -n /sbin/shutdown -r now' >/dev/null 2>&1 </dev/null &
        echo "REBOOTING in ~3s (sudo shutdown -r)"
        ;;
    disk)
        echo "free: $(df -h "$HOME" | awk 'NR==2{print $4" free of "$2}')"
        err="$(mktemp 2>/dev/null || echo /dev/null)"
        perl -e 'alarm 300; exec @ARGV' du -xk -d 3 "$HOME" 2>"$err" \
            | sort -rn | awk -F'\t' '$1 >= 1048576 {printf "%.0f GB %s\n", $1/1048576, $2}' \
            | sed "s|$HOME|~|" | head -20
        if [ "$err" != /dev/null ]; then
            echo "folders it could not read: $(grep -c -E 'not permitted|Permission denied' "$err")"
            rm -f "$err"
        fi
        echo "DISK-DONE"
        ;;
    messages30)
        before="$(defaults read com.apple.MobileSMS KeepMessageForDays 2>/dev/null)"
        defaults write com.apple.MobileSMS KeepMessageForDays -int 30
        notifyutil -p com.apple.MobileSMS.KeepMessages.changed >/dev/null 2>&1
        after="$(defaults read com.apple.MobileSMS KeepMessageForDays 2>/dev/null)"
        echo "messages keep: ${before:-forever} -> ${after:-unset} days"
        echo "messages folder: $(du -sh "$HOME/Library/Messages" 2>/dev/null | cut -f1)"
        if [ "$after" = 30 ]; then echo "MESSAGES30-DONE"; else echo "MESSAGES30-FAILED"; fi
        ;;
    oldpictures)
        att="$HOME/Library/Messages/Attachments"
        free_kb() { df -k / | awk 'NR==2 {print $4}'; }
        before="$(free_kb)"
        n=0
        if [ -d "$att" ]; then
            # -Btime: when the copy landed in Messages; -mtime: last change.
            # Both over 30 days, so a recent send of an old file stays.
            n="$(perl -e 'alarm 1200; exec @ARGV' find -x "$att" -type f -Btime +30 -mtime +30 -print -delete 2>/dev/null | wc -l | tr -d ' ')"
            find -x "$att" -mindepth 1 -type d -empty -delete 2>/dev/null
        fi
        after="$(free_kb)"
        echo "removed ${n:-0} Messages pictures older than 30 days"
        echo "freed: $(( (after - before) / 1048576 )) GB · free now: $(( after / 1048576 )) GB"
        echo "messages folder: $(du -sh "$HOME/Library/Messages" 2>/dev/null | cut -f1)"
        echo "OLDPICTURES-DONE"
        ;;
    google-login)
        # google_login.py writes only its four named files, only where the one
        # here is dead, and never prints one.
        .venv/bin/python -m automations.day_orchestrator.google_login --install-stdin 2>/dev/null \
            || echo "GOOGLE-LOGIN-FAILED"
        ;;
    google-login-check)
        .venv/bin/python -m automations.day_orchestrator.google_login --check 2>/dev/null \
            || echo "GOOGLE-LOGIN-FAILED"
        ;;
    *)
        echo "refused: a peer key may only run status, kick, reboot, disk, messages30, oldpictures, google-login or google-login-check (asked for: ${verb:-nothing})"
        exit 2
        ;;
esac
