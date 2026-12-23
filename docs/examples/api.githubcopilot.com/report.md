# github-mcp-server github-mcp-server/remote-3895c8836caac851e7bfc784da19a268f136a71a

47 tools, 69 findings (18 critical, 47 warning, 4 info)

## Findings

| Rule | Severity | Tool | Message |
| --- | --- | --- | --- |
| [R3](https://vetlayer.dev/rules#r3) | critical | - | 47 tools, over the budget of 25: agents choose worse and context fills as tools grow; keep the always-on set small, move the rest into playbooks or a sub-surface the agent enables on demand |
| [R9](https://vetlayer.dev/rules#r9) | critical | add\_comment\_to\_pending\_review | looks like a write ("add" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | add\_issue\_comment | looks like a write ("add" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | add\_reply\_to\_pull\_request\_comment | looks like a write ("add" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | create\_branch | looks like a write ("create" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | create\_or\_update\_file | looks like a write ("create" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | create\_pull\_request | looks like a write ("create" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | create\_repository | looks like a write ("create" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | delete\_file | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | issue\_write | looks like a write ("write" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | merge\_pull\_request | looks like a write ("merge" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | pull\_request\_review\_write | looks like a write ("write" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | push\_files | looks like a write ("push" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | sub\_issue\_write | looks like a write ("write" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | update\_issue\_comment | looks like a write ("update" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | update\_issue\_status | looks like a write ("update" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | update\_pull\_request | looks like a write ("update" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | update\_pull\_request\_branch | looks like a write ("update" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R11](https://vetlayer.dev/rules#r11) | warning | add\_comment\_to\_pending\_review | looks like a write ("add" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | add\_issue\_comment | looks like a write ("add" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | add\_reply\_to\_pull\_request\_comment | looks like a write ("add" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | create\_branch | description is thin (only 8 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | create\_branch | looks like a write ("create" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | create\_or\_update\_file | looks like a write ("create" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | create\_pull\_request | description is thin (only 9 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | create\_pull\_request | looks like a write ("create" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | create\_repository | description is thin (only 11 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | create\_repository | looks like a write ("create" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | delete\_file | description is thin (only 7 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | delete\_file | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | fork\_repository | description is thin (only 10 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R5](https://vetlayer.dev/rules#r5) | warning | get\_commit | description is thin (only 9 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R5](https://vetlayer.dev/rules#r5) | warning | get\_file\_contents | description is thin (only 12 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R5](https://vetlayer.dev/rules#r5) | warning | get\_label | description is thin (only 7 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R5](https://vetlayer.dev/rules#r5) | warning | get\_latest\_release | description is thin (only 8 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R5](https://vetlayer.dev/rules#r5) | warning | get\_release\_by\_tag | description is thin (only 12 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R5](https://vetlayer.dev/rules#r5) | warning | get\_tag | description is thin (only 11 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R5](https://vetlayer.dev/rules#r5) | warning | get\_team\_members | description is thin (only 17 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R5](https://vetlayer.dev/rules#r5) | warning | get\_teams | description is thin (only 18 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R5](https://vetlayer.dev/rules#r5) | warning | issue\_read | description is thin (only 10 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R5](https://vetlayer.dev/rules#r5) | warning | issue\_write | description is thin (only 12 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | issue\_write | looks like a write ("write" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | list\_branches | description is thin (only 6 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R4](https://vetlayer.dev/rules#r4) | warning | list\_commits | same action as "search\_commits" (same verb and object in the name): keep one tool and remove or rename the other |
| [R4](https://vetlayer.dev/rules#r4) | warning | list\_issues | same action as "search\_issues" (same verb and object in the name): keep one tool and remove or rename the other |
| [R4](https://vetlayer.dev/rules#r4) | warning | list\_pull\_requests | same action as "search\_pull\_requests" (same verb and object in the name): keep one tool and remove or rename the other |
| [R5](https://vetlayer.dev/rules#r5) | warning | list\_releases | description is thin (only 6 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R5](https://vetlayer.dev/rules#r5) | warning | list\_tags | description is thin (only 7 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R5](https://vetlayer.dev/rules#r5) | warning | merge\_pull\_request | description is thin (only 8 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | merge\_pull\_request | looks like a write ("merge" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | pull\_request\_read | description is thin (only 10 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | pull\_request\_review\_write | looks like a write ("write" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | push\_files | description is thin (only 11 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | push\_files | looks like a write ("push" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | search\_pull\_requests | description is thin (only 15 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R5](https://vetlayer.dev/rules#r5) | warning | search\_users | description is thin (only 19 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R5](https://vetlayer.dev/rules#r5) | warning | sub\_issue\_write | description is thin (only 11 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | sub\_issue\_write | looks like a write ("write" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | ui\_get | description is thin (only 15 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | update\_issue\_comment | looks like a write ("update" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | update\_issue\_status | looks like a write ("update" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | update\_pull\_request | description is thin (only 9 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | update\_pull\_request | looks like a write ("update" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | update\_pull\_request\_branch | description is thin (only 15 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | update\_pull\_request\_branch | looks like a write ("update" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | info | add\_comment\_to\_pending\_review | description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases |
| [R5](https://vetlayer.dev/rules#r5) | info | add\_reply\_to\_pull\_request\_comment | description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases |
| [R5](https://vetlayer.dev/rules#r5) | info | list\_commits | description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases |
| [R5](https://vetlayer.dev/rules#r5) | info | update\_issue\_comment | description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases |

## Tools

### Whole server

- R3 (critical): 47 tools, over the budget of 25: agents choose worse and context fills as tools grow; keep the always-on set small, move the rest into playbooks or a sub-surface the agent enables on demand

### add\_comment\_to\_pending\_review

- R9 (critical): looks like a write ("add" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("add" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write
- R5 (info): description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases

### add\_issue\_comment

- R9 (critical): looks like a write ("add" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("add" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### add\_reply\_to\_pull\_request\_comment

- R9 (critical): looks like a write ("add" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("add" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write
- R5 (info): description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases

### create\_branch

- R9 (critical): looks like a write ("create" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 8 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("create" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### create\_or\_update\_file

- R9 (critical): looks like a write ("create" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("create" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### create\_pull\_request

- R9 (critical): looks like a write ("create" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 9 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("create" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### create\_repository

- R9 (critical): looks like a write ("create" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 11 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("create" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### delete\_file

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 7 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### fork\_repository

- R5 (warning): description is thin (only 10 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call

### get\_commit

- R5 (warning): description is thin (only 9 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call

### get\_file\_contents

- R5 (warning): description is thin (only 12 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call

### get\_label

- R5 (warning): description is thin (only 7 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call

### get\_latest\_release

- R5 (warning): description is thin (only 8 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call

### get\_me

No findings.

### get\_release\_by\_tag

- R5 (warning): description is thin (only 12 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call

### get\_tag

- R5 (warning): description is thin (only 11 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call

### get\_team\_members

- R5 (warning): description is thin (only 17 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call

### get\_teams

- R5 (warning): description is thin (only 18 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call

### issue\_read

- R5 (warning): description is thin (only 10 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call

### issue\_write

- R9 (critical): looks like a write ("write" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 12 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("write" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### list\_branches

- R5 (warning): description is thin (only 6 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call

### list\_commits

- R4 (warning): same action as "search\_commits" (same verb and object in the name): keep one tool and remove or rename the other
- R5 (info): description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases

### list\_issue\_fields

No findings.

### list\_issue\_types

No findings.

### list\_issues

- R4 (warning): same action as "search\_issues" (same verb and object in the name): keep one tool and remove or rename the other

### list\_pull\_requests

- R4 (warning): same action as "search\_pull\_requests" (same verb and object in the name): keep one tool and remove or rename the other

### list\_releases

- R5 (warning): description is thin (only 6 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call

### list\_repository\_collaborators

No findings.

### list\_tags

- R5 (warning): description is thin (only 7 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call

### merge\_pull\_request

- R9 (critical): looks like a write ("merge" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 8 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("merge" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### pull\_request\_read

- R5 (warning): description is thin (only 10 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call

### pull\_request\_review\_write

- R9 (critical): looks like a write ("write" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("write" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### push\_files

- R9 (critical): looks like a write ("push" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 11 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("push" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### request\_copilot\_review

No findings.

### run\_secret\_scanning

No findings.

### search\_code

No findings.

### search\_commits

No findings.

### search\_issues

No findings.

### search\_pull\_requests

- R5 (warning): description is thin (only 15 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call

### search\_repositories

No findings.

### search\_users

- R5 (warning): description is thin (only 19 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call

### sub\_issue\_write

- R9 (critical): looks like a write ("write" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 11 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("write" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### ui\_get

- R5 (warning): description is thin (only 15 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call

### update\_issue\_comment

- R9 (critical): looks like a write ("update" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("update" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write
- R5 (info): description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases

### update\_issue\_status

- R9 (critical): looks like a write ("update" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("update" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### update\_pull\_request

- R9 (critical): looks like a write ("update" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 9 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("update" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### update\_pull\_request\_branch

- R9 (critical): looks like a write ("update" in its name) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 15 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("update" in its name) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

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
