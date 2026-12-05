# Lucy Optix — Chrome extension (Verizon offices)

Verizon's Optix refuses its data to any browser a program launches (proven 2026-11-06:
hidden, visible, bundled Chromium and real Chrome all got an empty profile list). The office's
own everyday Chrome gets it fine — so Lucy reads Optix from there.

Every 10 minutes during selling hours it re-applies **today's date** on the Lead Details tab the
office keeps open, counts per rep, and sends **counts** to the Lucy relay
under the office's key — knocks for the knock board, "Sale Made" for sale alerts.
The outcome rules are `rules.json`, shared with `automations/icd_alerts/optix_read.py`
(a test keeps them identical).

**Sold houses (1.0.3, Megan's OK 2026-12-02):** the rows marked *Sale Made* today also go out,
as their own call — address / city / state / zip / phone / customer-name fields plus the Verizon
order number in the disposition — and land on the relay's `VZ Sale Leads` tab. The Verizon Order
Log (`automations/verizon_office/order_log_tab.py`) joins them by Order #. A knocked house that
was NOT sold still leaves the computer as a count only. Needs the relay script from 2026-12
(`resources/icd-alerts-relay.gs`); an older relay answers "bad day" and takes nothing.

**The timer looks after itself (1.0.4, 2026-12-05):** Chrome does not promise to keep an alarm
across a restart or an update, and on 12/5 Nico's had gone -- nothing was read until he pressed
*Send my knocks now* at 2:25 PM. The add-on now checks for its alarm every time it wakes and
re-creates it (first read a minute later). The popup says **Automatic reads: ON / OFF** with the
time of the last one, and a timer read that fails files a `probe-optix-read` note to the relay.

**Updating an installed copy:** the folder updates itself with the Lucy agent; then
`chrome://extensions` → the ↻ reload arrow on the Lucy Optix card. Settings are kept.

## Install (on the office's ECO computer, ~1 min)
1. Chrome → `chrome://extensions` → **Developer mode** on.
2. **Load unpacked** → pick this `automations/icd_alerts/optix_extension` folder. Pin it.
3. Click the icon → **Office code** + **Lucy key** (from the Relay Keys tab) → tick **Test mode** first → Save.
4. In Optix: profile → **Dashboard** → **SMART LEADS** → **Lead Details**. Leave that tab open.
5. **Send my knocks now** → it should say "Test mode: N reps, N knocks". Then untick Test mode.

Nothing goes live for an office until it is on ECO and its rooms are approved (Megan 2026-11-06).
