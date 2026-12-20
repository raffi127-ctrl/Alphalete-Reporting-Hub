# Submitting an AT&T Residential escalation

Source: Carlos's Loom "Submitting an Escalation in Owner Bill" (2026-12-20).
"Owner Bill" = OwnerVille.

## Who does what

- **Claude** looks up the customer, writes the description, opens the form and
  fills every box.
- **A person (Carlos or Sebastian)** ticks "I'm not a robot" and presses
  **Submit**. The form is protected by ALTCHA (a bot check), and Claude does not
  get past bot checks, so it never presses Submit.

## Steps

1. **Get the values** (customer name or any of their phone numbers):

   ```bash
   python -m automations.rc_contact_sync.escalation "Pat Example" --reason "Trade-In Issue" --text "..."
   ```

   It reads the NDS Order Log tab (Vantura Master Sales Board), takes the
   customer's newest order, and prints each box. It refuses a reason that is not
   on the form's list, and it flags a description that names the rep.

2. **Open the form through OwnerVille** (the direct form link shows "No Active
   Residential Campaign" and empty owner boxes; only the OwnerVille button
   passes Carlos's account):
   v2.ownerville.com, signed in as Carlos → left menu **Webforms** →
   **ATT Residential Escalation Submission Form** → **Access**.
   Use the browser the person is signed in to (the built-in browser pane, or
   Claude in Chrome). Claude never types the password; the person signs in once.

3. **Fill the boxes**, typed on the page (never in the link: customer details
   do not go in a URL):

   | Box | Value |
   |---|---|
   | Escalation Type | ATT Wireless Customer Escalation (Internet / TV if that is the product) |
   | Escalation Reason | from the form's list, e.g. Trade-In Issue, Lost / Stolen in transit, Disputing Bill |
   | If Other, please explain | `na` unless the reason is Other |
   | Origin (Issue reported by...) | Customer |
   | SPM Order Number | the order's **DSI #** |
   | Account Number | **BAN** |
   | Customer Name / Email | from the order log |
   | Primary Phone Number | line 1's **Phone #** |
   | Detailed Description | what happened and what we need. **No rep names or other personal info** (the form says so) |
   | Email notifications | Yes (goes to the email on file for Carlos) |

4. **Hand off**: tell the person the form is filled and waiting, and ask them to
   tick "I'm not a robot" and press Submit. The "Thank you!" page means it went
   through.

## Notes

- One escalation per customer issue; the form is per order (SPM / BAN), not per line.
- Submitting sends the case to AT&T, so get Carlos's OK on the description first
  unless he already gave the wording.
