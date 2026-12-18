

def test_the_apex_job_builds_its_command_with_one_name_for_the_list():
    """A flag appended to a list that does not exist is a run lost.

    `--ssn-i9-ok` was appended to `cmd` in a block where the list is called
    `args`: UnboundLocalError, the whole job dead, 2026-12-18. Nothing in the
    apex_week branch may name a list other than the one it builds.
    """
    import inspect
    import re
    from automations.icd_alerts import office_jobs as OJ

    body = inspect.getsource(OJ)
    start = body.index('kind == "apex_week"')
    chunk = body[start:start + 6000]
    stray = sorted(set(re.findall(r"\b(cmd)\s*\+?=", chunk)))
    assert not stray, (
        "the apex_week branch builds `args`; it must not name %s" % stray)
