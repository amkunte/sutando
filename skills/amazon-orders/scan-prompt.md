# Amazon orders scan — prompt body

Update `skills/amazon-orders/state/orders.json` with the latest Amazon orders since 2026-01-01.

## Searches

Use these Gmail queries (paginate as needed):

```
from:(auto-confirm@amazon.com OR shipment-tracking@amazon.com OR order-update@amazon.com) after:2026/01/01
from:return@amazon.com after:2026/01/01
```

**Important:** do NOT search before 2026/01/01 even if pagination would let you. Owner has set this as the explicit history boundary.

## Per-message extraction

For each message returned, extract from the subject line:
- The item name (the part inside quotes after "Ordered:" / "Shipped:" / "Delivered:" — truncated by Amazon)
- Whether it's an Amazon order, Whole Foods Market, or Amazon Fresh (look at sender + subject prefix)
- The status (Ordered / Shipped / Out for delivery / Delivered)
- The date

For each "Ordered:" email (sender `auto-confirm@amazon.com`), call `get_thread` and read the body to extract:
- The full (un-truncated) item name(s) — the body has the full strings, useful for the `item` field
- `total_spent` — the `Grand Total: X USD` line. If $0.00, it was paid via gift card / rewards points; record `total_spent: 0.00` and add a note with the item subtotal so the owner has the line-item value.

Whole Foods / Amazon Fresh confirmation emails do NOT include a total in the email — set `total_spent: null` for those orders.

For multi-item orders (subjects ending in "and N more items"), use the first item name as the canonical title and add `"split_shipment": true` if multiple "Shipped" emails exist for the same first-item title.

## Returns / refunds (sender `return@amazon.com`)

Return-related subject patterns:
- **Return started** — "Your return summary" / "Return request confirmed for ..."
- **Dropped off (in transit)** — "Your return drop off confirmation" / "Dropoff confirmed for ..."
- **Refund issued** — "Your refund confirmation" / "Advance refund issued for ..."

Match the item-title in the subject (or body) to an existing order in `orders.json`. For each matched order, populate:
- `returns_started_date` — earliest "Return request confirmed" / "Your return summary" date for that item.
- `refund_issued_date` — latest "refund issued" date for that item.

If a single order had multiple items returned (e.g. a gift-card bundle), use earliest start + latest refund across all returns from that order. Items not present as their own entry in `orders.json` (because they were rolled into a bundle line) attach to the parent bundle order. Orders with no return emails get both fields `null`.

## Dedupe and merge

**Match Shipped/Delivered emails to an order by the `Order #` in the BODY, never by the subject
line.** Amazon's subjects are category counts, not identifiers, so they collide: on 2026-09-20 two
unrelated orders both produced `Shipped: 1 Electronics item`, and a single confirmation email
carried TWO order numbers (`111-9576444-5301055` and `111-5732897-0784236`) under one
`Ordered: 5 Electronics, Device Accessories, and other items` subject. Subject-matching therefore
filed a delivery against the wrong order and left a fully-delivered order sitting at `ordered`.
Record every order number you see in the order's `note`, and reuse it as the join key on later
scans. Cross-check with the shipment email's own ETA line — a "Arriving September 30 - October 9"
package cannot be the one a Sep 21 delivery email refers to.

Group by `(item-title, channel, ordered_date)`. For each group:
- `ordered_date`: from the "Ordered:" email (or first email seen)
- `shipped_date`: from the latest "Shipped:" email; null if not yet shipped
- `delivered_date`: from the "Delivered:" email; null if not yet delivered
- `status`: highest reached state — `delivered > out_for_delivery > shipped > ordered`
- `id`: REQUIRED, non-empty — a stable slug of the first few item-title words + `ordered_date` (e.g. `blossom-grid-silicone-2026-05-15`). The web UI keys off `id` (the manual "delivered?" mark looks orders up by it), so an order with no `id` cannot be acted on. Keep the same `id` for an order across scans so its state is stable.

Whole Foods / Amazon Fresh orders don't have item names in the subject — use the date as the disambiguator (one order per day per channel); their `id` is e.g. `whole-foods-<ordered_date>`.

**Preserve manual marks.** Load the existing `orders.json` first. If an order there has `delivery_source: "manual"`, keep its `delivered` status + `delivered_date` + `delivery_source` even when no "Delivered:" email exists — the user set it on the web UI. A scan must never revert a manually-delivered order back to "shipped".

## Diff vs previous scan

Snapshot the prior `orders.json` to `state/history/<previous-scan-date>.json` (skip if a snapshot from that date already exists). In the new `scan_history` entry, compute:
- `added`: orders in this scan not in previous (newly ordered since last run)
- `delivered_since_last`: orders that moved from `shipped` / `out_for_delivery` to `delivered` since last run

## Update state

Set `last_scan` to current ISO8601-with-timezone, write the updated `orders.json`. Append a `scan_history` entry.

## Notify

If `added.length > 0` OR `delivered_since_last.length > 0`, deliver this update:

```
📦 Amazon orders update:
+N newly ordered: <item titles>
✅ N just delivered: <item titles>
```

**Delivery — post to the Discord `#orders` channel** (deterministic; bypasses DM/Telegram proactive routing). Resolve the channel id from `discord-config.json` and post via the bot:
```bash
CH=$(python3 -c "import json,os;from pathlib import Path;ws=os.environ.get('SUTANDO_WORKSPACE',str(Path.home()/'.sutando/workspace'));print(json.load(open(Path(ws)/'state/discord-config.json')).get('channels',{}).get('orders',''))" 2>/dev/null)
if [ -n "$CH" ]; then python3 src/discord_post.py "$CH" "$MSG"; else printf '%s' "$MSG" > "results/proactive-amazon-orders-$(date +%s).txt"; fi
```
Post to the channel **OR** write the `results/proactive-*.txt` fallback — never both. The channel post is the sole delivery when `#orders` is configured; the `results/` fallback only fires when the key is absent.

If nothing changed, stay silent.
