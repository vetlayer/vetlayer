# recordings

0 critical, 5 warnings, 2 info.

3 found something, 9 need a tool list, and 2 need more than a tool list or recordings.

## Fourteen rules

| Rule | Title | Result | Where |
| --- | --- | --- | --- |
| [R1](https://vetlayer.dev/rules#r1) | Tools are tasks, not endpoints | Needs a tool list | - |
| [R2](https://vetlayer.dev/rules#r2) | A direct tool only where a record moves | Needs a tool list | - |
| [R3](https://vetlayer.dev/rules#r3) | Budget the always-on surface | Needs a tool list | - |
| [R4](https://vetlayer.dev/rules#r4) | Do not ship the same action under two names | Needs a tool list | - |
| [R5](https://vetlayer.dev/rules#r5) | A description says when to use the tool and when not to | Needs a tool list | - |
| [R6](https://vetlayer.dev/rules#r6) | Six required parameters at most | Needs a tool list | - |
| [R7](https://vetlayer.dev/rules#r7) | Enums over free strings where the set is known | Needs a tool list | - |
| [R8](https://vetlayer.dev/rules#r8) | Errors are instructions | Info | 2 tools |
| [R9](https://vetlayer.dev/rules#r9) | Every write proposes, then confirms, then executes | Needs a tool list | - |
| [R10](https://vetlayer.dev/rules#r10) | The agent can never do more than the person behind it | Needs the auth configuration | - |
| [R11](https://vetlayer.dev/rules#r11) | Writes are idempotent | Needs a tool list | - |
| [R12](https://vetlayer.dev/rules#r12) | Cap tool calls per session | Warning | The recordings |
| [R13](https://vetlayer.dev/rules#r13) | A playbook ships only if the plain-text version works | Needs your playbooks | - |
| [R14](https://vetlayer.dev/rules#r14) | Bound every result | Warning | 4 tools |

## Where to start

4 tools return answers larger than 700 bytes.

1. **Bound what the tools return** (R14, 4 tools)
   4 tools return answers larger than 700 bytes.
2. **Cap the tool calls a session may make** (R12, recordings)
   2 recorded sessions made more than 4 tool calls, of the 4 read. The most in one session is 5.

## Findings

### [R8](https://vetlayer.dev/rules#r8) Errors are instructions

Info, 2 tools

2 tools have error messages of fewer than 15 words, or that name no other tool and no parameter.

| Tool | As served | What the linter saw |
| --- | --- | --- |
| get\_ticket\_by\_id | - | 1 of 1 error message has fewer than 15 words, 1 of 1 names no other tool and no parameter. |
| \<unlisted\> | - | 1 of 1 error message has fewer than 15 words. |

Fix: Make the error say what went wrong and what to do next.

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
| get\_ticket\_by\_id | - | 1 of 7 measured answers is larger than 700 bytes (the largest is 769 bytes). |
| get\_tickets | - | 2 of 2 measured answers are larger than 700 bytes (the largest is 1171 bytes). |
| post\_ticket\_comments | - | 1 of 1 measured answer is larger than 700 bytes (the largest is 759 bytes). |
| put\_ticket\_by\_id | - | 1 of 1 measured answer is larger than 700 bytes (the largest is 773 bytes). |

Fix: Bound the size of what the tool returns, by paging it or capping it.

## Recordings

R1 to R7, R9 and R11 need a tool list, which this run did not read.

R8 could not check every error in full: for some, the recordings do not say how many words the message has, or whether it names another tool or a parameter.
