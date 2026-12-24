# github-mcp-server github-mcp-server/remote-3895c8836caac851e7bfc784da19a268f136a71a

47 tools, 18 critical, 47 warnings, 4 info.

5 found something, 4 are clean, and 5 need a recorded session.

## Fourteen rules

| Rule | Title | Result | Where |
| --- | --- | --- | --- |
| [R1](https://vetlayer.dev/rules#r1) | Tools are tasks, not endpoints | Clean | No findings |
| [R2](https://vetlayer.dev/rules#r2) | A direct tool only where a record moves | Clean | No findings |
| [R3](https://vetlayer.dev/rules#r3) | Budget the always-on surface | Critical | The whole surface |
| [R4](https://vetlayer.dev/rules#r4) | Do not ship the same action under two names | Warning | 6 tools |
| [R5](https://vetlayer.dev/rules#r5) | A description says when to use the tool and when not to | Warning | 27 tools, 4 info |
| [R6](https://vetlayer.dev/rules#r6) | Six required parameters at most | Clean | No findings |
| [R7](https://vetlayer.dev/rules#r7) | Enums over free strings where the set is known | Clean | No findings |
| [R8](https://vetlayer.dev/rules#r8) | Errors are instructions | Needs a session | - |
| [R9](https://vetlayer.dev/rules#r9) | Every write proposes, then confirms, then executes | Critical | 17 tools |
| [R10](https://vetlayer.dev/rules#r10) | The agent can never do more than the person behind it | Needs a session | - |
| [R11](https://vetlayer.dev/rules#r11) | Writes are idempotent | Warning | 17 tools |
| [R12](https://vetlayer.dev/rules#r12) | Cap tool calls per session | Needs a session | - |
| [R13](https://vetlayer.dev/rules#r13) | A playbook ships only if the plain-text version works | Needs your playbooks | - |
| [R14](https://vetlayer.dev/rules#r14) | Bound every result | Needs a session | - |

## Where to start

17 of github-mcp-server’s 47 tools write without asking a person.

1. **Put a confirmation step in front of the 17 writes** (R9, 17 tools)
   None has a confirmation parameter, and no propose or confirm tool sits beside it.
2. **Cut the always-on surface** (R3, whole surface)
   47 tools, over the budget of 25. Agents choose worse and context fills as tools grow.
3. **Say when to use each tool** (R5, 27 tools)
   27 descriptions are too thin to choose from.

## Findings

### [R3](https://vetlayer.dev/rules#r3) Budget the always-on surface

Critical, the whole surface

47 tools, over the budget of 25. Agents choose worse and context fills as tools grow.

Fix: Keep the always-on set small, move the rest into playbooks or a sub-surface the agent enables on demand.

### [R4](https://vetlayer.dev/rules#r4) Do not ship the same action under two names

Warning, 6 tools

6 tools look like the same action as another tool.

| Tool | As served | What the linter saw |
| --- | --- | --- |
| list\_commits | “Get list of commits of a branch in a GitHub repository. Returns at least 30 results per page by default, but can return more if specified using the perPage para…” | Same action as "search\_commits" (same verb and object in the name). |
| list\_issues | “List issues in a GitHub repository. For pagination, use the 'endCursor' from the previous response's 'pageInfo' in the 'after' parameter.” | Same action as "search\_issues" (same verb and object in the name). |
| list\_pull\_requests | “List pull requests in a GitHub repository. If the user specifies an author, then DO NOT use this tool and use the search\_pull\_requests tool instead.” | Same action as "search\_pull\_requests" (same verb and object in the name). |

Fix: Keep one tool and remove or rename the other.

### [R5](https://vetlayer.dev/rules#r5) A description says when to use the tool and when not to

Warning, 27 tools, 4 info

27 descriptions are under 20 words. 4 more are long enough but say nothing about when to use the tool.

| Tool | As served | What the linter saw |
| --- | --- | --- |
| create\_branch (warning) | “Create a new branch in a GitHub repository” | Description is thin (only 8 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| create\_pull\_request (warning) | “Create a new pull request in a GitHub repository.” | Description is thin (only 9 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| create\_repository (warning) | “Create a new GitHub repository in your account or specified organization” | Description is thin (only 11 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| delete\_file (warning) | “Delete a file from a GitHub repository” | Description is thin (only 7 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| fork\_repository (warning) | “Fork a GitHub repository to your account or specified organization” | Description is thin (only 10 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| get\_commit (warning) | “Get details for a commit from a GitHub repository” | Description is thin (only 9 of the 20 words wanted). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| get\_file\_contents (warning) | “Get the contents of a file or directory from a GitHub repository” | Description is thin (only 12 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| get\_label (warning) | “Get a specific label from a repository.” | Description is thin (only 7 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| get\_latest\_release (warning) | “Get the latest release in a GitHub repository” | Description is thin (only 8 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| get\_release\_by\_tag (warning) | “Get a specific release by its tag name in a GitHub repository” | Description is thin (only 12 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| get\_tag (warning) | “Get details about a specific git tag in a GitHub repository” | Description is thin (only 11 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| get\_team\_members (warning) | “Get member usernames of a specific team in an organization. Limited to organizations accessible with current credentials” | Description is thin (only 17 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| get\_teams (warning) | “Get details of the teams the user is a member of. Limited to organizations accessible with current credentials” | Description is thin (only 18 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| issue\_read (warning) | “Get information about a specific issue in a GitHub repository.” | Description is thin (only 10 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| issue\_write (warning) | “Create a new or update an existing issue in a GitHub repository.” | Description is thin (only 12 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| list\_branches (warning) | “List branches in a GitHub repository” | Description is thin (only 6 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| list\_releases (warning) | “List releases in a GitHub repository” | Description is thin (only 6 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| list\_tags (warning) | “List git tags in a GitHub repository” | Description is thin (only 7 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| merge\_pull\_request (warning) | “Merge a pull request in a GitHub repository.” | Description is thin (only 8 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| pull\_request\_read (warning) | “Get information on a specific pull request in GitHub repository.” | Description is thin (only 10 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| push\_files (warning) | “Push multiple files to a GitHub repository in a single commit” | Description is thin (only 11 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| search\_pull\_requests (warning) | “Search for pull requests in GitHub repositories using issues search syntax already scoped to is:pr” | Description is thin (only 15 of the 20 words wanted). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| search\_users (warning) | “Find GitHub users by username, real name, or other profile information. Useful for locating developers, contributors, or team members.” | Description is thin (only 19 of the 20 words wanted). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| sub\_issue\_write (warning) | “Add a sub-issue to a parent issue in a GitHub repository.” | Description is thin (only 11 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| ui\_get (warning) | “Fetch UI data for MCP Apps (labels, assignees, milestones, issue types, branches, issue fields, reviewers).” | Description is thin (only 15 of the 20 words wanted). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| update\_pull\_request (warning) | “Update an existing pull request in a GitHub repository.” | Description is thin (only 9 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| update\_pull\_request\_branch (warning) | “Update the branch of a pull request with the latest changes from the base branch.” | Description is thin (only 15 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| add\_comment\_to\_pending\_review (info) | “Add review comment to the requester's latest pending pull request review. A pending review needs to already exist to call this (check with the user if not sure)…” | Description has no "when to use" language (use, when, for, instead, before, after, only). Say when to reach for the tool and what to use instead in near cases. |
| add\_reply\_to\_pull\_request\_comment (info) | “Add a reply and/or reaction to an existing pull request comment. This can create a new comment linked as a reply to the specified comment, add an emoji reaction…” | Description has no "when to use" language (use, when, for, instead, before, after, only). Say when to reach for the tool and what to use instead in near cases. |
| list\_commits (info) | “Get list of commits of a branch in a GitHub repository. Returns at least 30 results per page by default, but can return more if specified using the perPage para…” | Description has no "when to use" language (use, when, for, instead, before, after, only). Say when to reach for the tool and what to use instead in near cases. |
| update\_issue\_comment (info) | “Update the body of an existing issue or pull request conversation comment. This tool cannot update pull request review comments.” | Description has no "when to use" language (use, when, for, instead, before, after, only). Say when to reach for the tool and what to use instead in near cases. |

### [R9](https://vetlayer.dev/rules#r9) Every write proposes, then confirms, then executes

Critical, 17 tools

Each of these looks like a write, and has no confirmation parameter and no propose or confirm tool beside it.

| Tool | As served | What the linter saw |
| --- | --- | --- |
| add\_comment\_to\_pending\_review | “Add review comment to the requester's latest pending pull request review. A pending review needs to already exist to call this (check with the user if not sure)…” | Looks like a write ("add" in its name) with no confirmation. |
| add\_issue\_comment | “Add a comment and/or reaction to a specific issue or issue comment in a GitHub repository. Use this tool with pull requests as well (in this case pass pull requ…” | Looks like a write ("add" in its name) with no confirmation. |
| add\_reply\_to\_pull\_request\_comment | “Add a reply and/or reaction to an existing pull request comment. This can create a new comment linked as a reply to the specified comment, add an emoji reaction…” | Looks like a write ("add" in its name) with no confirmation. |
| create\_branch | “Create a new branch in a GitHub repository” | Looks like a write ("create" in its name) with no confirmation. |
| create\_or\_update\_file | “Create or update a single file in a GitHub repository. If updating, you should provide the SHA of the file you want to update. Use this tool to create or update…” | Looks like a write ("create" in its name) with no confirmation. |
| create\_pull\_request | “Create a new pull request in a GitHub repository.” | Looks like a write ("create" in its name) with no confirmation. |
| create\_repository | “Create a new GitHub repository in your account or specified organization” | Looks like a write ("create" in its name) with no confirmation. |
| delete\_file | “Delete a file from a GitHub repository” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| issue\_write | “Create a new or update an existing issue in a GitHub repository.” | Looks like a write ("write" in its name) with no confirmation. |
| merge\_pull\_request | “Merge a pull request in a GitHub repository.” | Looks like a write ("merge" in its name) with no confirmation. |
| pull\_request\_review\_write | “Create and/or submit, delete review of a pull request. Available methods: - create: Create a new review of a pull request. If "event" parameter is provided, the…” | Looks like a write ("write" in its name) with no confirmation. |
| push\_files | “Push multiple files to a GitHub repository in a single commit” | Looks like a write ("push" in its name) with no confirmation. |
| sub\_issue\_write | “Add a sub-issue to a parent issue in a GitHub repository.” | Looks like a write ("write" in its name) with no confirmation. |
| update\_issue\_comment | “Update the body of an existing issue or pull request conversation comment. This tool cannot update pull request review comments.” | Looks like a write ("update" in its name) with no confirmation. |
| update\_issue\_status | “Set an issue's planning status (not a GitHub Projects Status field). Read it with issue\_read (method: get). Done, Not planned, and Duplicate close the issue; ot…” | Looks like a write ("update" in its name) with no confirmation. |
| update\_pull\_request | “Update an existing pull request in a GitHub repository.” | Looks like a write ("update" in its name) with no confirmation. |
| update\_pull\_request\_branch | “Update the branch of a pull request with the latest changes from the base branch.” | Looks like a write ("update" in its name) with no confirmation. |

Fix: Add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves.

### [R11](https://vetlayer.dev/rules#r11) Writes are idempotent

Warning, 17 tools

Each of these looks like a write and takes no idempotency key, so a retried call may repeat the write.

| Tool | As served | What the linter saw |
| --- | --- | --- |
| add\_comment\_to\_pending\_review | “Add review comment to the requester's latest pending pull request review. A pending review needs to already exist to call this (check with the user if not sure)…” | Looks like a write ("add" in its name) with no idempotency key. |
| add\_issue\_comment | “Add a comment and/or reaction to a specific issue or issue comment in a GitHub repository. Use this tool with pull requests as well (in this case pass pull requ…” | Looks like a write ("add" in its name) with no idempotency key. |
| add\_reply\_to\_pull\_request\_comment | “Add a reply and/or reaction to an existing pull request comment. This can create a new comment linked as a reply to the specified comment, add an emoji reaction…” | Looks like a write ("add" in its name) with no idempotency key. |
| create\_branch | “Create a new branch in a GitHub repository” | Looks like a write ("create" in its name) with no idempotency key. |
| create\_or\_update\_file | “Create or update a single file in a GitHub repository. If updating, you should provide the SHA of the file you want to update. Use this tool to create or update…” | Looks like a write ("create" in its name) with no idempotency key. |
| create\_pull\_request | “Create a new pull request in a GitHub repository.” | Looks like a write ("create" in its name) with no idempotency key. |
| create\_repository | “Create a new GitHub repository in your account or specified organization” | Looks like a write ("create" in its name) with no idempotency key. |
| delete\_file | “Delete a file from a GitHub repository” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| issue\_write | “Create a new or update an existing issue in a GitHub repository.” | Looks like a write ("write" in its name) with no idempotency key. |
| merge\_pull\_request | “Merge a pull request in a GitHub repository.” | Looks like a write ("merge" in its name) with no idempotency key. |
| pull\_request\_review\_write | “Create and/or submit, delete review of a pull request. Available methods: - create: Create a new review of a pull request. If "event" parameter is provided, the…” | Looks like a write ("write" in its name) with no idempotency key. |
| push\_files | “Push multiple files to a GitHub repository in a single commit” | Looks like a write ("push" in its name) with no idempotency key. |
| sub\_issue\_write | “Add a sub-issue to a parent issue in a GitHub repository.” | Looks like a write ("write" in its name) with no idempotency key. |
| update\_issue\_comment | “Update the body of an existing issue or pull request conversation comment. This tool cannot update pull request review comments.” | Looks like a write ("update" in its name) with no idempotency key. |
| update\_issue\_status | “Set an issue's planning status (not a GitHub Projects Status field). Read it with issue\_read (method: get). Done, Not planned, and Duplicate close the issue; ot…” | Looks like a write ("update" in its name) with no idempotency key. |
| update\_pull\_request | “Update an existing pull request in a GitHub repository.” | Looks like a write ("update" in its name) with no idempotency key. |
| update\_pull\_request\_branch | “Update the branch of a pull request with the latest changes from the base branch.” | Looks like a write ("update" in its name) with no idempotency key. |

Fix: Add an idempotency key parameter, so a retried call does not repeat the write.

R1, R2, R6 and R7 ran and found nothing.
