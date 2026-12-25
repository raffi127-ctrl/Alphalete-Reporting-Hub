"""One visit, every login: Sterling (+ Gmail codes), Blue Ink, Apex.

Safe to run again: whatever is already saved is skipped. Each one can be
skipped, and one failing does not stop the next. SENDS NOTHING.
"""
import sys

try:
    from carlos_sterling import apex, blueink, signin as S
except ImportError:            # run by hand from its own folder
    import apex
    import blueink
    import signin as S


def step(name, mod, bring):
    if S.load_creds(mod.CREDS):
        return "already done"
    try:
        if not S.yes_no("Next: %s\n\nHave ready: %s" % (name, bring), "Start", "Skip"):
            return "skipped"
        if mod is S:
            # signin.main says and reports its own result.
            return "done" if S.main(["--setup"]) == 0 else "NOT DONE (see above)"
        words = mod.setup()
    except S.Cancelled:
        return "skipped"
    except Exception as e:  # noqa: BLE001
        # A browser error can quote what was being typed: only our words go out.
        why = str(e) if isinstance(e, S.Stop) else "unexpected %s" % type(e).__name__
        S.report("%s setup failed: %s" % (name, why), mod.STAGE)
        return "NOT DONE: " + why
    S.report("%s setup: %s" % (name, words), mod.STAGE)
    return "done, " + words


def main():
    results = []
    for name, mod, bring in (
            ("Sterling", S, "your Sterling User ID and password, and the Gmail app password"),
            ("Blue Ink", blueink, "your own Blue Ink email and password"),
            ("Apex", apex, "your Apex user name and password")):
        S.say("\n%s" % name.upper())
        results.append((name, step(name, mod, bring)))
        S.say("  %s" % results[-1][1])
    S.say("\n----- ALL FINISHED -----")
    for name, r in results:
        S.say("  %-9s %s" % (name, r))
    S.say("Nothing was sent to anyone. To redo one that didn't work, paste the same line again.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
