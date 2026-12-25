---
name: triage-a-ticket
description: Look at the open tickets, read one, and find out who raised it.
tools:
  - get_tickets
  - get_ticket_by_id
  - get_customer_by_id
---

# Triage a ticket

1. Call `get_tickets` with the status `open` to see what is waiting.
2. Pick one and call `get_ticket_by_id` with its number.
3. Call `get_customer_by_id` with the customer number on the ticket, so the reply can
   address the right person.

This playbook only reads. It never changes a ticket.
