"""Build the interactive check-in message (Block Kit).

Deliberately un-blocky: a header, one line of ask, and a single tidy
multi-select grouped by team — leaders just open the dropdown and tick names,
then hit one button. No wall of text listing every rep.

Slack note: in a POSTED message (not a modal) the multi-select's current
selection rides along in every later `block_actions` payload as
`state.values`, so the "Log promotions" button can read what was picked.
"""
from __future__ import annotations

from . import config as C


def _opt(rep):
    # value = the rep's cleaned name; the handler re-reads the board for the
    # trainer, so the value stays short (< 75 char Slack cap). We deliberately do
    # NOT show the board's level here — the leader sets the level in the "Promoted
    # to" dropdown, so showing the board's (possibly-stale) level is confusing
    # (Megan 2026-07-28). Keep just the name + tenure week for context.
    label = f"{rep.name} ({rep.field})" if rep.field else rep.name
    return {"text": {"type": "plain_text", "text": label[:75]}, "value": rep.name[:75]}


def build_message(week_label, reps_by_team, *, final_call: bool = False,
                  preview: bool = False):
    """`reps_by_team` = {team: [Rep]} of PROMOTABLE reps. Returns Block Kit blocks.

    `preview=True` stamps the submit button so the handler NEVER writes the sheet
    for this card, regardless of the listener's PROMO_WRITE — used for the test DM.
    """
    n = sum(len(v) for v in reps_by_team.values())
    groups = []
    for team, reps in reps_by_team.items():
        if not reps:
            continue
        groups.append({
            # Slack option-group labels are plain_text (no bold markdown), so we
            # UPPERCASE the team to make it stand out (Megan 2026-07-28).
            "label": {"type": "plain_text", "text": team.upper()[:75]},
            "options": [_opt(r) for r in reps],
        })

    if final_call:
        title = f"⏰ Final Call — Promotions · {week_label}"
        ask = ("*Last chance before the Leader's Call.* Anyone who leveled up "
               "this week and isn't logged yet — pick them now and hit "
               "*Log promotions*.")
    else:
        title = f"🏆 Weekly Promotion Check-In · {week_label}"
        ask = ("*Did anyone level up this week?* Pick every rep who got promoted "
               "and hit *Log promotions* — I'll add them to tonight's recognition "
               "sheet with their trainer.")

    select = {
        "type": "multi_static_select",
        "action_id": C.ACTION_PICK,
        "placeholder": {"type": "plain_text", "text": "Pick reps who got promoted…"},
        "option_groups": groups,
    }
    # The "Promoted to" single-select. The leader sets the level for the batch —
    # we no longer infer it from the board (it can already be bumped). Default to
    # the first choice (Level 1), the most common promotion.
    level_opts = [{"text": {"type": "plain_text", "text": lbl}, "value": rec}
                  for (lbl, rec) in C.LEVEL_CHOICES]
    level_select = {
        "type": "static_select", "action_id": C.ACTION_LEVEL,
        "placeholder": {"type": "plain_text", "text": "Level…"},
        "options": level_opts, "initial_option": level_opts[0],
    }
    blocks = [
        {"type": "header", "text": {"type": "plain_text", "text": title}},
        {"type": "section", "text": {"type": "mrkdwn", "text": ask}},
        # A multi-select is only valid as a section ACCESSORY (Slack rejects it in
        # an actions block). block_id is what the handler reads from state.values.
        {"type": "section", "block_id": C.BLOCK_CALLBACK,
         "text": {"type": "mrkdwn", "text": "*Who got promoted* (grouped by team)"},
         "accessory": select},
        {"type": "section", "block_id": C.ACTION_LEVEL,
         "text": {"type": "mrkdwn", "text": "*Promoted to*"},
         "accessory": level_select},
        {"type": "actions", "elements": [
            {"type": "button", "action_id": C.ACTION_SUBMIT, "style": "primary",
             "value": "preview" if preview else "live",
             "text": {"type": "plain_text", "text": "✅ Log promotions"}},
            {"type": "button", "action_id": C.ACTION_NONE,
             "text": {"type": "plain_text", "text": "No promotions this week"}},
            {"type": "button", "action_id": C.ACTION_REMOVE,
             "value": "preview" if preview else "live",
             "text": {"type": "plain_text", "text": "✏️ Remove a mistake"}},
        ]},
        {"type": "context", "elements": [{"type": "mrkdwn",
            "text": f"Reading the Sales Board · {week_label} · {n} reps eligible · "
                    f"promotions log to Monday's recognition sheet"}]},
    ]
    return blocks


def build_org_message(week_label, *, final_call: bool = False,
                      preview: bool = False):
    """The ORG card for #top-leaders-alphalete-org (Megan 2026-11-17).

    The org's leaders are NOT on Raf's Sales Board, so a pick-list read off that
    board would offer them the wrong office's reps. This card asks instead: one
    button that opens a short form (rep's first/last name and trainer typed in,
    ICD and level picked). Same cadence, same recognition sheet — the ICD they
    pick becomes the row's Owner.

    The #alphalete-lvl1-chat card is untouched: that one stays the board
    pick-list, Raf's reps only.
    """
    if final_call:
        title = f"⏰ Final Call — Promotions · {week_label}"
        ask = ("*Last chance before the Leader's Call.* Anyone in the org who "
               "leveled up this week and isn't logged yet — hit *Add a "
               "promotion* and fill in their details.")
    else:
        title = f"🏆 Weekly Promotion Check-In · {week_label}"
        ask = ("*Did anyone level up this week?* Hit *Add a promotion* and tell "
               "me the rep, their trainer, their ICD and the new level — I'll "
               "add them to tonight's recognition sheet. One rep per form; add "
               "as many as you like.")
    return [
        {"type": "header", "text": {"type": "plain_text", "text": title}},
        {"type": "section", "text": {"type": "mrkdwn", "text": ask}},
        {"type": "actions", "elements": [
            {"type": "button", "action_id": C.ACTION_ADD, "style": "primary",
             "value": "preview" if preview else "live",
             "text": {"type": "plain_text", "text": "➕ Add a promotion"}},
            {"type": "button", "action_id": C.ACTION_NONE,
             "text": {"type": "plain_text", "text": "No promotions this week"}},
            {"type": "button", "action_id": C.ACTION_REMOVE,
             "value": "preview" if preview else "live",
             "text": {"type": "plain_text", "text": "✏️ Remove a mistake"}},
        ]},
        {"type": "context", "elements": [{"type": "mrkdwn",
            "text": f"{week_label} · promotions log to Monday's recognition "
                    "sheet under the ICD you pick"}]},
    ]


def _icd_option_field(opts):
    """Slack caps a static_select at 100 options — past that the whole modal
    fails to open. Under the cap: a plain list. Over it: A-Z groups of <= 100
    (option_groups), so a growing roster never breaks the form."""
    if len(opts) <= 100:
        return {"options": opts}
    groups = [opts[i:i + 100] for i in range(0, len(opts), 100)]
    return {"option_groups": [
        {"label": {"type": "plain_text",
                   "text": f"{g[0]['text']['text'][:1].upper()}–"
                           f"{g[-1]['text']['text'][:1].upper()}"},
         "options": g} for g in groups]}


def manual_modal(week_label, *, channel: str = "", ts: str = "",
                 preview: bool = False):
    """The org card's form: rep name + trainer typed in, ICD + level picked.

    Free text needs a modal — Slack rejects an `input` block in a posted
    message. private_metadata carries the card's channel+ts (so the receipt
    lands under it) and the preview stamp (so a preview card never writes).
    """
    import json
    from . import icds as I
    pm = json.dumps({"channel": channel, "ts": ts, "week": week_label,
                     "preview": bool(preview)})

    def _text(block_id, label, placeholder):
        return {"type": "input", "block_id": block_id,
                "label": {"type": "plain_text", "text": label},
                "element": {"type": "plain_text_input", "action_id": "v",
                            "placeholder": {"type": "plain_text",
                                            "text": placeholder[:150]}}}

    icd_opts = [{"text": {"type": "plain_text", "text": lbl[:75]},
                 "value": val[:75]} for (lbl, val) in I.icd_choices()]
    level_opts = [{"text": {"type": "plain_text", "text": lbl}, "value": rec}
                  for (lbl, rec) in C.LEVEL_CHOICES]
    return {
        "type": "modal", "callback_id": C.MANUAL_CALLBACK, "private_metadata": pm,
        "title": {"type": "plain_text", "text": "Log a promotion"},
        "submit": {"type": "plain_text", "text": "Log it"},
        "close": {"type": "plain_text", "text": "Cancel"},
        "blocks": [
            {"type": "section", "text": {"type": "mrkdwn",
             "text": f"Who got promoted this week (*{week_label}*)?"}},
            _text(C.FIELD_FIRST, "Rep's first name", "Jordan"),
            _text(C.FIELD_LAST, "Rep's last name", "Reyes"),
            _text(C.FIELD_TRAINER, "Their trainer", "First and last name"),
            {"type": "input", "block_id": C.FIELD_ICD,
             "label": {"type": "plain_text", "text": "Their ICD (office owner)"},
             "element": {"type": "static_select", "action_id": "v",
                         "placeholder": {"type": "plain_text", "text": "Pick the ICD…"},
                         **_icd_option_field(icd_opts)}},
            {"type": "input", "block_id": C.FIELD_LEVEL,
             "label": {"type": "plain_text", "text": "Promoted to"},
             "element": {"type": "static_select", "action_id": "v",
                         "placeholder": {"type": "plain_text", "text": "Level…"},
                         "options": level_opts, "initial_option": level_opts[0]}},
        ],
    }


def manual_logged_blocks(week_label, rep, trainer, icd, level, result, *,
                         actor: str = ""):
    """Thread receipt after one form submit on the org card."""
    by = f" by <@{actor}>" if actor else ""
    if result.get("added"):
        note = "" if result.get("wrote") else "  _(preview — sheet not changed)_"
        text = (f":trophy: *Logged{by}* to the <{result['link']}|{result['tab']} "
                f"recognition tab>{note}:\n"
                f"• *{rep}* — {level}\n"
                f"   _trainer {trainer} · ICD {icd}_")
    else:
        text = (f":information_source: *{rep}* is already on the "
                f"<{result['link']}|{result['tab']} tab> for {week_label} — "
                "nothing logged twice.")
    return [{"type": "section", "text": {"type": "mrkdwn", "text": text}}]


def confirmation_blocks(week_label, result, *, actor: str = ""):
    """Replace the card after a submit. `result` = recognition.append_promotions()."""
    added = result.get("added", [])
    dup = result.get("skipped_dup", [])
    by = f" by <@{actor}>" if actor else ""
    if added:
        lines = "\n".join(f"• *{name}*" for name in added)
        head = (f":trophy: *Logged {len(added)} promotion"
                f"{'s' if len(added) != 1 else ''}{by}* to the "
                f"<{result['link']}|{result['tab']} recognition tab>:")
        text = f"{head}\n{lines}"
        if dup:
            text += f"\n_Already on the sheet (skipped): {', '.join(dup)}._"
    else:
        text = (f":information_source: Nothing new to log{by}"
                + (f" — already on the sheet: {', '.join(dup)}." if dup
                   else " for this week."))
    return [{"type": "section", "text": {"type": "mrkdwn", "text": text}}]


def remove_modal(week_label, logged, *, channel: str = "", ts: str = "",
                 preview: bool = False, org: bool = False):
    """A modal listing what THIS CARD logged this week, to un-log a mistake.
    `logged` = [(rep, recognition)]. private_metadata carries the card's channel+ts
    (so the submission can reply under it), the preview flag (so a preview card's
    remove never writes the sheet) and `org` — which card asked, so the removal
    stays inside that card's own rows (the org card can't clear Raf's, and the
    office card can't clear another ICD's)."""
    import json
    pm = json.dumps({"channel": channel, "ts": ts, "week": week_label,
                     "preview": bool(preview), "org": bool(org)})
    if not logged:
        return {
            "type": "modal", "callback_id": C.REMOVE_CALLBACK,
            "private_metadata": pm,
            "title": {"type": "plain_text", "text": "Remove a promotion"},
            "close": {"type": "plain_text", "text": "Close"},
            "blocks": [{"type": "section", "text": {"type": "mrkdwn",
                "text": f"Nothing is logged yet for *{week_label}* from this office "
                        "— nothing to remove."}}],
        }
    opts = [{"text": {"type": "plain_text",
                      "text": f"{rep} · {rec}"[:75]}, "value": rep[:75]}
            for (rep, rec) in logged]
    return {
        "type": "modal", "callback_id": C.REMOVE_CALLBACK, "private_metadata": pm,
        "title": {"type": "plain_text", "text": "Remove a promotion"},
        "submit": {"type": "plain_text", "text": "Remove"},
        "close": {"type": "plain_text", "text": "Cancel"},
        "blocks": [
            {"type": "section", "text": {"type": "mrkdwn",
             "text": f"Pick anyone logged by mistake for *{week_label}* — I'll clear "
                     "their row from the recognition sheet."}},
            {"type": "input", "block_id": C.ACTION_REMOVE_PICK,
             "label": {"type": "plain_text", "text": "Remove from the sheet"},
             "element": {"type": "multi_static_select", "action_id": "v",
                         "placeholder": {"type": "plain_text", "text": "Pick reps to remove…"},
                         "options": opts}},
        ],
    }


def removed_blocks(week_label, result, *, actor: str = ""):
    """Thread receipt after a removal."""
    removed = result.get("removed", [])
    by = f" by <@{actor}>" if actor else ""
    if removed:
        lines = "\n".join(f"• *{name}*" for name in removed)
        note = "" if result.get("wrote") else "  _(preview — sheet not changed)_"
        return [{"type": "section", "text": {"type": "mrkdwn",
                 "text": f":wastebasket: *Removed {len(removed)}{by}* from the "
                         f"<{result['link']}|{result['tab']} tab>{note}:\n{lines}"}}]
    return [{"type": "section", "text": {"type": "mrkdwn",
             "text": f":information_source: Nothing removed{by} — those reps weren't "
                     "found among this office's logged rows."}}]


def none_blocks(week_label, *, actor: str = ""):
    by = f" <@{actor}>" if actor else ""
    return [{"type": "section", "text": {"type": "mrkdwn",
             "text": f":white_check_mark: No promotions logged for *{week_label}*"
                     f" — thanks{by}."}}]
