# stripe-mcp 1.0.0

11 tools, 1 critical, 8 warnings.

6 found something, 3 are clean, and 5 need a recorded session.

## Fourteen rules

| Rule | Title | Result | Where |
| --- | --- | --- | --- |
| [R1](https://vetlayer.dev/rules#r1) | Tools are tasks, not endpoints | Clean | No findings |
| [R2](https://vetlayer.dev/rules#r2) | A direct tool only where a record moves | Warning | The whole surface |
| [R3](https://vetlayer.dev/rules#r3) | Budget the always-on surface | Clean | No findings |
| [R4](https://vetlayer.dev/rules#r4) | Do not ship the same action under two names | Warning | 1 pair |
| [R5](https://vetlayer.dev/rules#r5) | A description says when to use the tool and when not to | Warning | 2 tools |
| [R6](https://vetlayer.dev/rules#r6) | Six required parameters at most | Warning | 2 tools |
| [R7](https://vetlayer.dev/rules#r7) | Enums over free strings where the set is known | Clean | No findings |
| [R8](https://vetlayer.dev/rules#r8) | Errors are instructions | Needs a session | - |
| [R9](https://vetlayer.dev/rules#r9) | Every write proposes, then confirms, then executes | Critical | 1 tool |
| [R10](https://vetlayer.dev/rules#r10) | The agent can never do more than the person behind it | Needs a session | - |
| [R11](https://vetlayer.dev/rules#r11) | Writes are idempotent | Warning | 2 tools |
| [R12](https://vetlayer.dev/rules#r12) | Cap tool calls per session | Needs a session | - |
| [R13](https://vetlayer.dev/rules#r13) | A playbook ships only if the plain-text version works | Needs your playbooks | - |
| [R14](https://vetlayer.dev/rules#r14) | Bound every result | Needs a session | - |

## Where to start

One of stripe-mcp’s 11 tools looks like a write with no confirmation step.

1. **Add a confirmation step to one tool that looks like a write** (R9, 1 tool)
   It has no confirmation parameter, and no propose or confirm tool sits beside it.
2. **Keep one tool per action** (R4, 1 pair)
   2 tools look like the same action as another tool.
3. **Write fuller descriptions for 2 tools** (R5, 2 tools)
   2 descriptions are under 20 words.

## Findings

### [R2](https://vetlayer.dev/rules#r2) A direct tool only where a record moves

Warning, the whole surface

8 tools look like reads and 2 look like writes.

Fix: Fold the reads into a few broad search tools with filters, and keep one tool per write.

### [R4](https://vetlayer.dev/rules#r4) Do not ship the same action under two names

Warning, 1 pair

Two tools look like the same action.

| Tool | As served | What the linter saw |
| --- | --- | --- |
| stripe\_api\_search | “Deprecated: \`stripe\_api\_search\` has been replaced by \`stripe\_search\`. Do not call this tool. Call \`stripe\_search\` instead to search Stripe API operations.” | Looks like the same action as "stripe\_api\_read" (same verb and object in the name). |

Fix: Keep one tool and remove or rename the other.

### [R5](https://vetlayer.dev/rules#r5) A description says when to use the tool and when not to

Warning, 2 tools

2 descriptions are under 20 words.

| Tool | As served | What the linter saw |
| --- | --- | --- |
| search\_stripe\_documentation | “Deprecated: \`search\_stripe\_documentation\` has been replaced by \`stripe\_search\`. Do not call this tool. Call \`stripe\_search\` instead to search Stripe documentati…” | Description is thin (only 19 of the 20 words wanted). |
| get\_stripe\_account\_info | “This will get the account info for the logged in Stripe account.” | Description is thin (only 12 of the 20 words wanted). |

Fix: Say what the tool does, when to use it, what to use instead in near cases, and add one example call.

### [R6](https://vetlayer.dev/rules#r6) Six required parameters at most

Warning, 2 tools

2 tools ask for more than six required parameters or take a free-form object.

| Tool | As served | What the linter saw |
| --- | --- | --- |
| stripe\_api\_read | parameters (object) “All path, query, and request-body values for the API call. Include path parameters here, named as in the path's curly braces (e.g. 'id' for /v1/customers/{id}).…” | Parameter "parameters" is a free-form object with no schema. |
| stripe\_api\_write | parameters (object) “All path, query, and request-body values for the API call. Include path parameters here, named as in the path's curly braces (e.g. 'id' for /v1/customers/{id}).…” | Parameter "parameters" is a free-form object with no schema. |

Fix: Replace it with a few typed parameters.

### [R9](https://vetlayer.dev/rules#r9) Every write proposes, then confirms, then executes

Critical, 1 tool

It looks like a write, and has no confirmation parameter and no propose or confirm tool beside it.

| Tool | As served | What the linter saw |
| --- | --- | --- |
| send\_stripe\_feedback | “Share feedback about Stripe's products. Submit when the user gives product feedback or you observe something concrete that worked or failed. Do not report model…” | Looks like a write ("send" in its name) with no confirmation. |

Fix: Add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves.

### [R11](https://vetlayer.dev/rules#r11) Writes are idempotent

Warning, 2 tools

Each of these looks like a write and takes no idempotency key, so a retried call may repeat the write.

| Tool | As served | What the linter saw |
| --- | --- | --- |
| send\_stripe\_feedback | “Share feedback about Stripe's products. Submit when the user gives product feedback or you observe something concrete that worked or failed. Do not report model…” | Looks like a write ("send" in its name) with no idempotency key. |
| stripe\_api\_write | “Write data via any Stripe API POST/PATCH/PUT/DELETE operation: 1. Use an operation ID returned by stripe\_search. Do not infer or guess operation IDs. 2. Use str…” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |

Fix: Add an idempotency key parameter, so a retried call does not repeat the write.

R1, R3 and R7 ran and found nothing.
