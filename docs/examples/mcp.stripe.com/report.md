# stripe-mcp 1.0.0

11 tools, 9 findings (1 critical, 8 warning)

## Findings

| Rule | Severity | Tool | Message |
| --- | --- | --- | --- |
| [R9](https://vetlayer.dev/rules#r9) | critical | send\_stripe\_feedback | looks like a write ("send" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R2](https://vetlayer.dev/rules#r2) | warning | - | 8 read tools for 2 write tools, three to one or more: fold the reads into a few broad search tools with filters, and keep one tool per write |
| [R5](https://vetlayer.dev/rules#r5) | warning | get\_stripe\_account\_info | description is thin (only 12 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R5](https://vetlayer.dev/rules#r5) | warning | search\_stripe\_documentation | description is thin (only 19 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | send\_stripe\_feedback | looks like a write ("send" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R6](https://vetlayer.dev/rules#r6) | warning | stripe\_api\_read | parameter "parameters" is a free-form object with no schema: replace it with a few typed parameters |
| [R4](https://vetlayer.dev/rules#r4) | warning | stripe\_api\_search | same action as "stripe\_api\_read" (same verb and object in the name): keep one tool and remove or rename the other |
| [R6](https://vetlayer.dev/rules#r6) | warning | stripe\_api\_write | parameter "parameters" is a free-form object with no schema: replace it with a few typed parameters |
| [R11](https://vetlayer.dev/rules#r11) | warning | stripe\_api\_write | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |

## Tools

### Whole server

- R2 (warning): 8 read tools for 2 write tools, three to one or more: fold the reads into a few broad search tools with filters, and keep one tool per write

### stripe\_implementation\_planner

No findings.

### send\_stripe\_feedback

- R9 (critical): looks like a write ("send" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("send" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### search\_stripe\_documentation

- R5 (warning): description is thin (only 19 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call

### stripe\_search

No findings.

### get\_stripe\_account\_info

- R5 (warning): description is thin (only 12 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call

### stripe\_api\_search

- R4 (warning): same action as "stripe\_api\_read" (same verb and object in the name): keep one tool and remove or rename the other

### stripe\_api\_details

No findings.

### stripe\_api\_read

- R6 (warning): parameter "parameters" is a free-form object with no schema: replace it with a few typed parameters

### stripe\_api\_write

- R6 (warning): parameter "parameters" is a free-form object with no schema: replace it with a few typed parameters
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### get\_balance\_summary

No findings.

### stripe\_analytics

No findings.

## Rules

| Rule | Severity | Title |
| --- | --- | --- |
| [R1](https://vetlayer.dev/rules#r1) | critical | Tools are tasks, not endpoints |
| [R2](https://vetlayer.dev/rules#r2) | warning | A direct tool only where a record moves |
| [R3](https://vetlayer.dev/rules#r3) | critical | Budget the always-on surface |
| [R4](https://vetlayer.dev/rules#r4) | warning | Do not ship the same action under two names |
| [R5](https://vetlayer.dev/rules#r5) | critical | A description says when to use the tool and when not to |
| [R6](https://vetlayer.dev/rules#r6) | warning | Six required parameters at most |
| [R7](https://vetlayer.dev/rules#r7) | warning | Enums over free strings where the set is known |
| [R9](https://vetlayer.dev/rules#r9) | critical | Every write proposes, then confirms, then executes |
| [R11](https://vetlayer.dev/rules#r11) | warning | Writes are idempotent |
