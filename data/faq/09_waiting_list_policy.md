---
doc_id: faq-waiting-list-policy
title: Waiting List Policy
category: waiting_list
language: en
---

# Waiting List Policy

When all slots for a technician or appliance skill are full, customers may join the prioritized **waiting list**.

## Eligibility and Priority Order
- Waiting-list entries are ranked by **priority number** (Priority 1 is offered first).
- An entry is eligible for a freed slot only when the assigned technician has the **matching appliance skill**.
- Example priorities in our demo dataset: `WL-001` (Priority 1, `ac`), `WL-002` (Priority 2, `washing_machine`), `WL-003` (Priority 3, `refrigerator`), `WL-004` (Priority 4, `microwave`).

## Explicit Customer Acceptance Required
- When a confirmed visit is cancelled or rescheduled away from a slot, that freed slot may be **offered** to the highest-priority eligible waiting-list customer.
- A waiting-list booking is **NEVER silently confirmed**. Explicit customer acceptance (`accepted = true`) is mandatory before the slot is locked into the final schedule.
- If the offered customer declines or does not accept, the slot remains open to be offered to the next eligible waiting-list customer.
- Once accepted, the booking is committed inside a PostgreSQL transaction protected by double-booking constraints.
