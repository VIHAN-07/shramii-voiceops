---
doc_id: faq-rescheduling-policy
title: Rescheduling Policy
category: rescheduling
language: en
---

# Rescheduling Policy

Customers may request to reschedule tomorrow's visit to another valid appointment window, **subject to technician slot availability and appliance skill match**.

## How to Reschedule
- During the automated confirmation call, press **3** to request rescheduling.
- Provide an exact slot from the four fixed IST windows: `09:00-11:00`, `11:00-13:00`, `14:00-16:00`, or `16:00-18:00`.

## Availability and Double-Booking Rules
- Rescheduling **cannot overwrite or bump another customer's confirmed slot**.
- All technician slots are protected by transactional database locking and PostgreSQL exclusion/partial-unique constraints to prevent double-booking.
- If the requested slot is fully booked or no technician with the matching appliance skill is free in that window, the Decision Agent proposes **available alternative slots** and routes the request to **human review** when needed.
- Vague requests such as "come sometime after lunch, maybe" are not rescheduled automatically; the agent asks the customer to pick an exact two-hour slot.

## Rescheduling Fee
- Rescheduling before the original slot starts is free of charge.
- When the visit eventually takes place, only the standard **INR 249** inspection and diagnosis fee applies for the diagnostic visit.
