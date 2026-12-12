"""What goes into Apex for one person — and nothing about where it came from.

Lifted out of run.py unchanged so the OFFICE computers can use it. run.py
imports the sales board, which imports the terminated-reps reader, which needs
Google Sheets: an office Mac has no business pulling any of that in just to
reuse one pure function, and shipping it would have dragged the whole Hub onto
machines that only ever read a calendar (2026-11-08).

run.py still exposes `apex_values` by importing it from here, so every existing
caller and every test is unchanged.
"""
from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING, Dict

if TYPE_CHECKING:          # annotations only -- never imported at run time, so
    from automations.apex_new_starts import board as BRD        # noqa: F401
    from automations.apex_new_starts import blueink_data as BID  # noqa: F401


def apex_values(c: BRD.Candidate, hire: BID.NewHire,
                office_key: str = "", settings: dict = None) -> dict:
    """Everything that goes into Apex for one person, from three sources.

      the I-9        who they are   -- name, address, DOB, email, phone
      the board      when they started -- the date of their CR (classroom)
                     cell -- and their gender, from the column Megan added
      DEFAULTS       how this office hires -- Sales Rep, $10/hr, Texas,
                     Commissions, Weekly. Same for everyone, so they are
                     settings rather than data.
      the W-4        what the tax tab needs -- what they claim for dependents,
                     in dollars, and their filing status.

    The three pages are filled from ONE dict: whichever page is on screen,
    plan_fill matches what belongs to it and reports the rest as absent.

    Anything missing is simply absent from the dict; nothing is invented. The
    caller reports the gap and skips rather than typing a placeholder into
    somebody's payroll record.
    """
    from automations.apex_new_starts import apex as AX
    v = dict(hire.fillable())               # SSN cannot be in here -- see
                                            # NewHire.fillable
    v.update(AX.DEFAULTS)
    v.update(AX.TAX_DEFAULTS)

    # THE RATE IS THE OFFICE'S, NOT A CONSTANT (Megan, 2026-11-12: "Rate of
    # pay is something that we should ask the ICD upon enrollment ... to make
    # sure we're putting the right information for their office here"). The
    # $10.00 in DEFAULTS is Alphalete's. Apex will not save without a rate, so
    # a missing one has to hold the person back and say so -- typing somebody
    # else's number onto a payroll record is the one outcome nobody would see
    # was wrong.
    # HANDED IN, OR READ HERE. `office_steps` answers both of these off the
    # relay workbook with gspread, and AN OFFICE'S OWN COMPUTER HAS NO GOOGLE
    # ACCESS AT ALL -- so on the machine this whole path exists to run on, the
    # read always raised, the `except` below read that as "nobody answered",
    # and the two state fields were dropped for every person of every office,
    # every week. Raf's 12/12 send: 26 counted, 0 ready, all 26 held with
    # "this office's enrolment has no State Working In, State to be taxed in"
    # -- while that office's row has said Texas for both since 11/24.
    #
    # So the caller may hand the answers in: the job is asked for by the Hub,
    # which CAN read that tab, and it travels with the job the way `genders`
    # already does. Same reasoning as the gender: these are facts about the
    # office, and none of them can add or remove a person from the week.
    # Absent from what was handed in still means nobody answered, so a person
    # is still held back and named -- this opens no door to a blank state.
    if office_key:
        # OUTSIDE THE TRY. Everything below names `OS`, and it used to be
        # imported inside the try that reads the rate -- so an import that
        # failed left a NameError waiting a few lines down instead of the
        # "nobody answered" the except was written for. This module ships to
        # office machines, so the import itself is not the fragile part; the
        # reads are.
        from automations.icd_onboarding import office_steps as OS
        said = None
        if settings:
            said = str(settings.get("rate") or "").strip() or None
        try:
            said = said or OS.rate_of_pay(office_key)
        except Exception:      # noqa: BLE001 -- unreadable is not "use ours"
            pass
        if said:
            v["rate"] = said
        elif str(office_key).strip().lower() != "raf":
            v.pop("rate", None)

        # EVERYTHING ELSE APEX ASKS, the same way (Megan, 2026-11-19: "this
        # should be on the enrollment form so we can have them enter in what
        # is correct for them"). Position, pay basis, pay frequency,
        # department, country and security role all reached the code as
        # Alphalete's constants, so an office that never answered got
        # Alphalete's answers on its people's records.
        #
        # ANSWERED VALUES OVERLAY; the rest keep the default. That is safe for
        # a job description -- a wrong one is visible to anyone who reads the
        # record -- but NOT for the two state fields, which land on a tax
        # record where "Texas" on a Florida office is wrong and invisible.
        # Those are dropped instead, exactly like the rate, so the person is
        # held back and named rather than filed under another company's state.
        if settings:
            mine = {k: str(v).strip() for k, v in settings.items()
                    if k != "rate" and str(v or "").strip()}
            unanswered = [f for f in OS.APEX_MUST_ASK if not mine.get(f)]
        else:
            try:
                mine = OS.apex_settings(office_key)
                unanswered = OS.apex_unanswered(office_key)
            except Exception:  # noqa: BLE001 -- unreadable is not "use ours"
                mine, unanswered = {}, list(OS.APEX_MUST_ASK)
        v.update(mine)
        for field in unanswered:
            v.pop(field, None)
    email = v.pop("email", "")
    # APPSTREAM'S ADDRESS WINS OVER THE PACKET'S. Megan, 2026-11-24:
    # ApplicantStream "should be the MAIN thing we check". Kimble Townsend's
    # packet that day read `Tkimble501-@gmail.com` where AppStream and the
    # board both had `Tkimble5011@gmail.com` -- a hyphen where the last digit
    # belongs, which is what a boxed-character form does to a signature read.
    #
    # This is NOT the date-of-birth rule ("whatever date they put in is what
    # we enter because it's their form"). A wrong date is the employee's own
    # answer on their own form; a wrong ACCOUNT EMAIL means the sign-in and
    # every password reset go nowhere, and we hold a second, better copy of
    # it. Where the two differ, the disagreement is said out loud rather than
    # resolved quietly.
    said = str(getattr(c, "email", "") or "").strip()
    if said and email and said.lower() != str(email).strip().lower():
        # Said out loud by whoever is printing these values -- this function
        # is pure and takes no logger, so the disagreement travels WITH the
        # values rather than being dropped.
        v["_email_was"] = str(email).strip()
        email = said
    elif said and not email:
        email = said
    if email:
        v["account_email"] = email
        # Only needed for somebody being CREATED: the ones already on the
        # Pending tab have an account and it is not ours to change.
        #
        # THE FULL EMAIL, lower-cased (Megan, 2026-11-10: "use the full
        # email"). This REPLACES her 2026-09-09 "just use their email but
        # leave off the @gmail.com part" -- the live roster settled it. David
        # Flores's existing record is `dflore1381@gmail.com`, so the old rule
        # would have created people under a different convention from everyone
        # already in Apex, and a username is what somebody signs in with.
        # Lower-cased because that record is, while the signed packet spells
        # his address with a capital D.
        v["username"] = email.strip().lower()
        # NOT the user name. The new starts are ALREADY in Apex, sitting on the
        # Pending tab with their account created (Megan, 2026-09-09) -- which is
        # also why Apex rejected the email as "already being used": it was this
        # company's own existing record. The job is completing those profiles,
        # so the account fields are left exactly as they are.
    if c.hire_date:
        # Kept for the preview and the Slack thread. It is NOT typed: on a
        # Pending record the Hire Date is already set and shown as plain text.
        v["hire_date"] = c.hire_date.strftime("%m/%d/%Y")

    # The I-9 does not speak Apex. Two values need converting, and both fail
    # SILENTLY if they aren't -- a dropdown handed something it doesn't have
    # simply stays on 'Select', with no error anywhere.
    st = (v.get("state") or "").strip().upper()
    if st in AX.STATE_NAMES:
        v["state"] = AX.STATE_NAMES[st]     # 'TX' -> 'Texas'
    elif st:
        v.pop("state")                      # unrecognised: report, don't guess
    dob = _us_date(v.get("dob"))
    if dob:
        v["dob"] = dob
    else:
        v.pop("dob", None)

    phone = v.pop("phone", "")
    if phone:
        v[AX.PHONE_FIELD] = phone

    # Gender comes off the board's own column (Megan added it 2026-09-03).
    # Blank stays blank: an empty cell means nobody has said, and a name is not
    # evidence. The operator fills it, and the preview says who needs it.
    gender = _gender(c.gender)
    if gender:
        v["gender"] = gender

    # --- the tax tab, off the W-4 -------------------------------------------
    # Apex's 'Claim Dependents' wants DOLLARS, which is what the W-4 already
    # states -- no converting to a count. Prefer the form's own total; fall
    # back to 3a + 3b when whoever filled it left the total blank.
    dep = _dollars(hire.values.get("dep_total"))
    if dep is None:
        a = _dollars(hire.values.get("child_credit"))
        b = _dollars(hire.values.get("other_dep_credit"))
        dep = None if a is None and b is None else (a or 0) + (b or 0)
    # Apex REQUIRES Claim Dependants, and a blank W-4 Step 3 means they claim
    # nothing -- which is $0, not "unknown". Leaving it empty made Apex refuse
    # the tax page for everyone who didn't fill Step 3, which is most people.
    v["claim_dependents"] = f"{dep or 0:.2f}"

    # All three filing-status boxes are identified now (see MARITAL_BY_FLAG).
    ticked = [flag for flag in AX.MARITAL_BY_FLAG
              if str(hire.values.get(flag) or "").strip().lower() == "true"]
    if len(ticked) == 1:
        v["marital_status"] = AX.MARITAL_BY_FLAG[ticked[0]]
    elif not ticked:
        # NOBODY ticked is an answer now, not a gap: "Assume single and no
        # dependents if they don't fill out" (2026-09-10, via Megan). It is
        # still reported as an assumption -- filled AND flagged -- because it
        # is our reading of a blank box, not something they stated.
        v["marital_status"] = AX.MARITAL_SINGLE
        v["claim_dependents"] = f"{dep or 0:.2f}"
    # More than one ticked is left alone. That is a contradiction on a signed
    # form, and picking one of them would be inventing the answer.
    return v


def _dollars(value):
    """'4,000' -> 4000.0, or None when the box was left empty."""
    raw = str(value or "").replace(",", "").replace("$", "").strip()
    try:
        return float(raw)
    except ValueError:
        return None


def _gender(value) -> str:
    """The board's value as Apex's dropdown spells it, or '' if unrecognised."""
    raw = str(value or "").strip().lower()
    if raw in ("f", "female", "woman"):
        return "Female"
    if raw in ("m", "male", "man"):
        return "Male"
    return str(value or "").strip()


def _us_date(value) -> str:
    """A date the way Apex's boxes write one: M/D/YYYY, no leading zeros.

    The I-9 hands back whatever the person typed, and Apex's own records read
    '6/28/2004'. Anything unparseable comes back empty so the caller drops it --
    a birthday is not a field to approximate.
    """
    raw = str(value or "").strip()
    if not raw:
        return ""
    for fmt in ("%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d", "%m-%d-%Y"):
        try:
            d = dt.datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
        return f"{d.month}/{d.day}/{d.year}"
    return ""


