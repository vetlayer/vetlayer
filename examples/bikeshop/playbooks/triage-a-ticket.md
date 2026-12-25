---
name: triage-a-ticket
description: Look at the open tickets, read one, and look up a customer by number.
tools:
  - get_tickets
  - get_ticket_by_id
  - get_customer_by_id
---

# Triage a ticket

1. Call `get_tickets` with the status `open` to see what is waiting.
2. Pick one and call `get_ticket_by_id` with its number. The ticket carries the customer's
   name and phone, the bike, the problem, the priority and the due date.
3. If the person at the counter gives a customer number, call `get_customer_by_id` with it to
   see the contact details on file.

This playbook only reads. It never changes a ticket.
