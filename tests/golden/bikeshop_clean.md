# bikeshop

11 tools, 0 critical, 0 warnings.

9 are clean, and 5 need a recorded session.

## Fourteen rules

| Rule | Title | Result | Where |
| --- | --- | --- | --- |
| [R1](https://vetlayer.dev/rules#r1) | Tools are tasks, not endpoints | Clean | No findings |
| [R2](https://vetlayer.dev/rules#r2) | A direct tool only where a record moves | Clean | No findings |
| [R3](https://vetlayer.dev/rules#r3) | Budget the always-on surface | Clean | No findings |
| [R4](https://vetlayer.dev/rules#r4) | Do not ship the same action under two names | Clean | No findings |
| [R5](https://vetlayer.dev/rules#r5) | A description says when to use the tool and when not to | Clean | No findings |
| [R6](https://vetlayer.dev/rules#r6) | Six required parameters at most | Clean | No findings |
| [R7](https://vetlayer.dev/rules#r7) | Enums over free strings where the set is known | Clean | No findings |
| [R8](https://vetlayer.dev/rules#r8) | Errors are instructions | Needs a session | - |
| [R9](https://vetlayer.dev/rules#r9) | Every write proposes, then confirms, then executes | Clean | No findings |
| [R10](https://vetlayer.dev/rules#r10) | The agent can never do more than the person behind it | Needs a session | - |
| [R11](https://vetlayer.dev/rules#r11) | Writes are idempotent | Clean | No findings |
| [R12](https://vetlayer.dev/rules#r12) | Cap tool calls per session | Needs a session | - |
| [R13](https://vetlayer.dev/rules#r13) | A playbook ships only if the plain-text version works | Needs your playbooks | - |
| [R14](https://vetlayer.dev/rules#r14) | Bound every result | Needs a session | - |

## Where to start

Nothing to fix. Every rule that reads a tool list came back clean.

Run the same check in CI so it stays that way.

```
vetlayer lint --url https://mcp.example.com/mcp --fail-on warning
```

## What was read

The 11 tool names, in the order the server lists them.

- search\_tickets
- get\_ticket
- find\_customer
- propose\_create\_ticket
- create\_ticket
- propose\_update\_ticket
- update\_ticket
- propose\_delete\_ticket
- delete\_ticket
- propose\_add\_ticket\_comment
- add\_ticket\_comment
