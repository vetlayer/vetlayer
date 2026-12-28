# bikeshop

9 tools, 5 critical, 26 warnings, 2 info.

10 found something, 2 are clean, and 2 need more than a tool list or recordings.

## Fourteen rules

| Rule | Title | Result | Where |
| --- | --- | --- | --- |
| [R1](https://vetlayer.dev/rules#r1) | Tools are tasks, not endpoints | Critical | The whole surface |
| [R2](https://vetlayer.dev/rules#r2) | A direct tool only where a record moves | Clean | No findings |
| [R3](https://vetlayer.dev/rules#r3) | Budget the always-on surface | Clean | No findings |
| [R4](https://vetlayer.dev/rules#r4) | Do not ship the same action under two names | Warning | 1 pair |
| [R5](https://vetlayer.dev/rules#r5) | A description says when to use the tool and when not to | Warning | 9 tools |
| [R6](https://vetlayer.dev/rules#r6) | Six required parameters at most | Warning | 4 tools |
| [R7](https://vetlayer.dev/rules#r7) | Enums over free strings where the set is known | Warning | 3 tools |
| [R8](https://vetlayer.dev/rules#r8) | Errors are instructions | Info | 2 tools |
| [R9](https://vetlayer.dev/rules#r9) | Every write proposes, then confirms, then executes | Critical | 4 tools |
| [R10](https://vetlayer.dev/rules#r10) | The agent can never do more than the person behind it | Needs the auth configuration | - |
| [R11](https://vetlayer.dev/rules#r11) | Writes are idempotent | Warning | 4 tools |
| [R12](https://vetlayer.dev/rules#r12) | Cap tool calls per session | Warning | The recordings |
| [R13](https://vetlayer.dev/rules#r13) | A playbook ships only if the plain-text version works | Needs your playbooks | - |
| [R14](https://vetlayer.dev/rules#r14) | Bound every result | Warning | 4 tools |

## Where to start

Four of bikeshop’s nine tools look like writes with no confirmation step.

1. **Add a confirmation step to 4 tools that look like writes** (R9, 4 tools)
   None has a confirmation parameter, and no propose or confirm tool sits beside it.
2. **Name tools for tasks, not endpoints** (R1, whole surface)
   8 of the 9 names are a verb and a noun in the shape of a REST endpoint.
3. **Write fuller descriptions for 9 tools** (R5, 9 tools)
   9 descriptions are under 20 words. None of them says when to reach for the tool.

## Findings

### [R1](https://vetlayer.dev/rules#r1) Tools are tasks, not endpoints

Critical, the whole surface

8 of the 9 tool names are a verb and a noun in the shape of a REST endpoint.

Named like an endpoint: get\_tickets, list\_tickets, get\_ticket\_by\_id, post\_tickets, put\_ticket\_by\_id, delete\_ticket, get\_customers, get\_customer\_by\_id

Not named like an endpoint: post\_ticket\_comments

Fix: Design tools around the tasks an agent carries out, not one per endpoint.

### [R4](https://vetlayer.dev/rules#r4) Do not ship the same action under two names

Warning, 1 pair

Two tools look like the same action.

| Tool | As served | What the linter saw |
| --- | --- | --- |
| get\_tickets | “Get tickets.” | Looks like the same action as "list\_tickets" (same verb and object in the name; near-identical descriptions). |

Fix: Keep one tool and remove or rename the other.

### [R5](https://vetlayer.dev/rules#r5) A description says when to use the tool and when not to

Warning, 9 tools

9 descriptions are under 20 words.

| Tool | As served | What the linter saw |
| --- | --- | --- |
| get\_tickets | “Get tickets.” | Description is thin (only 2 of the 20 words wanted; nothing saying when to use it). |
| list\_tickets | “Get tickets.” | Description is thin (only 2 of the 20 words wanted; nothing saying when to use it). |
| get\_ticket\_by\_id | “Get ticket.” | Description is thin (only 2 of the 20 words wanted; nothing saying when to use it). |
| post\_tickets | “Create ticket.” | Description is thin (only 2 of the 20 words wanted; nothing saying when to use it). |
| put\_ticket\_by\_id | “Update ticket.” | Description is thin (only 2 of the 20 words wanted; nothing saying when to use it). |
| delete\_ticket | “Delete ticket.” | Description is thin (only 2 of the 20 words wanted; nothing saying when to use it). |
| get\_customers | “Get customers.” | Description is thin (only 2 of the 20 words wanted; nothing saying when to use it). |
| get\_customer\_by\_id | “Get customer.” | Description is thin (only 2 of the 20 words wanted; nothing saying when to use it). |
| post\_ticket\_comments | “Add comment.” | Description is thin (only 2 of the 20 words wanted; nothing saying when to use it). |

Fix: Say what the tool does, when to use it, what to use instead in near cases, and add one example call.

### [R6](https://vetlayer.dev/rules#r6) Six required parameters at most

Warning, 4 tools

4 tools ask for more than six required parameters or take a free-form object.

| Tool | As served | What the linter saw |
| --- | --- | --- |
| get\_tickets | options (object) “Options.” | Parameter "options" is a free-form object with no schema. Replace it with a few typed parameters. |
| list\_tickets | options (object) “Options.” | Parameter "options" is a free-form object with no schema. Replace it with a few typed parameters. |
| post\_tickets | “Create ticket.” | Has 7 required parameters, over the limit of six. Make some optional with defaults, or split the tool by task. |
| put\_ticket\_by\_id | “Update ticket.” | Has 9 required parameters, over the limit of six. Make some optional with defaults, or split the tool by task. |

### [R7](https://vetlayer.dev/rules#r7) Enums over free strings where the set is known

Warning, 3 tools

3 tools list the allowed values in a description, with no enum in the schema.

| Tool | As served | What the linter saw |
| --- | --- | --- |
| get\_tickets | status (string) “Status filter: open, in\_progress, done” | Parameter "status" lists its allowed values in the description but has no enum. |
| list\_tickets | status (string) “Status filter: open, in\_progress, done” | Parameter "status" lists its allowed values in the description but has no enum. |
| put\_ticket\_by\_id | status (string) “Status: open, in\_progress, done” | Parameter "status" lists its allowed values in the description but has no enum. |

Fix: Add an enum that lists the allowed values.

### [R8](https://vetlayer.dev/rules#r8) Errors are instructions

Info, 2 tools

2 tools have error messages of fewer than 15 words, or that name no other tool and no parameter.

| Tool | As served | What the linter saw |
| --- | --- | --- |
| get\_ticket\_by\_id | “Get ticket.” | 1 of 1 error message has fewer than 15 words, 1 of 1 names no other tool and no parameter. |
| \<unlisted\> | - | 1 of 1 error message has fewer than 15 words. |

Fix: Make the error say what went wrong and what to do next.

### [R9](https://vetlayer.dev/rules#r9) Every write proposes, then confirms, then executes

Critical, 4 tools

Each of these looks like a write, and has no confirmation parameter and no propose or confirm tool beside it.

| Tool | As served | What the linter saw |
| --- | --- | --- |
| post\_tickets | “Create ticket.” | Looks like a write ("post" in its name) with no confirmation. |
| put\_ticket\_by\_id | “Update ticket.” | Looks like a write ("put" in its name) with no confirmation. |
| delete\_ticket | “Delete ticket.” | Looks like a write ("delete" in its name) with no confirmation. |
| post\_ticket\_comments | “Add comment.” | Looks like a write ("post" in its name) with no confirmation. |

Fix: Add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves.

### [R11](https://vetlayer.dev/rules#r11) Writes are idempotent

Warning, 4 tools

Each of these looks like a write and takes no idempotency key, so a retried call may repeat the write.

| Tool | As served | What the linter saw |
| --- | --- | --- |
| post\_tickets | “Create ticket.” | Looks like a write ("post" in its name) with no idempotency key. |
| put\_ticket\_by\_id | “Update ticket.” | Looks like a write ("put" in its name) with no idempotency key. |
| delete\_ticket | “Delete ticket.” | Looks like a write ("delete" in its name) with no idempotency key. |
| post\_ticket\_comments | “Add comment.” | Looks like a write ("post" in its name) with no idempotency key. |

Fix: Add an idempotency key parameter, so a retried call does not repeat the write.

### [R12](https://vetlayer.dev/rules#r12) Cap tool calls per session

Warning, the recordings

2 recorded sessions made more than 4 tool calls, of the 4 read. The most in one session is 5.

| Tool | As served | What the linter saw |
| --- | --- | --- |
| The recordings | - | 2 of 4 recorded sessions made more than 4 tool calls (the most in one session: 5). |

Fix: Cap the tool calls a session may make.

### [R14](https://vetlayer.dev/rules#r14) Bound every result

Warning, 4 tools

4 tools return answers larger than 700 bytes.

| Tool | As served | What the linter saw |
| --- | --- | --- |
| get\_tickets | “Get tickets.” | 2 of 2 measured answers are larger than 700 bytes (the largest is 1171 bytes). |
| get\_ticket\_by\_id | “Get ticket.” | 1 of 7 measured answers is larger than 700 bytes (the largest is 769 bytes). |
| put\_ticket\_by\_id | “Update ticket.” | 1 of 1 measured answer is larger than 700 bytes (the largest is 773 bytes). |
| post\_ticket\_comments | “Add comment.” | 1 of 1 measured answer is larger than 700 bytes (the largest is 759 bytes). |

Fix: Bound the size of what the tool returns, by paging it or capping it.

R2 and R3 ran and found nothing.

## Recordings

R8 could not check every error in full: for some, the recordings do not say how many words the message has, or whether it names another tool or a parameter.
