# linear-agent 0.1.0

139 tools, 94 critical, 175 warnings, 26 info.

6 found something, 3 are clean, and 5 need a recorded session.

## Fourteen rules

| Rule | Title | Result | Where |
| --- | --- | --- | --- |
| [R1](https://vetlayer.dev/rules#r1) | Tools are tasks, not endpoints | Clean | No findings |
| [R2](https://vetlayer.dev/rules#r2) | A direct tool only where a record moves | Clean | No findings |
| [R3](https://vetlayer.dev/rules#r3) | Budget the always-on surface | Critical | The whole surface |
| [R4](https://vetlayer.dev/rules#r4) | Do not ship the same action under two names | Warning | 13 tools |
| [R5](https://vetlayer.dev/rules#r5) | A description says when to use the tool and when not to | Warning | 62 tools, 26 info |
| [R6](https://vetlayer.dev/rules#r6) | Six required parameters at most | Warning | 9 tools |
| [R7](https://vetlayer.dev/rules#r7) | Enums over free strings where the set is known | Clean | No findings |
| [R8](https://vetlayer.dev/rules#r8) | Errors are instructions | Needs a session | - |
| [R9](https://vetlayer.dev/rules#r9) | Every write proposes, then confirms, then executes | Critical | 93 tools |
| [R10](https://vetlayer.dev/rules#r10) | The agent can never do more than the person behind it | Needs a session | - |
| [R11](https://vetlayer.dev/rules#r11) | Writes are idempotent | Warning | 93 tools |
| [R12](https://vetlayer.dev/rules#r12) | Cap tool calls per session | Needs a session | - |
| [R13](https://vetlayer.dev/rules#r13) | A playbook ships only if the plain-text version works | Needs your playbooks | - |
| [R14](https://vetlayer.dev/rules#r14) | Bound every result | Needs a session | - |

## Where to start

93 of linear-agent’s 139 tools look like writes with no confirmation step.

1. **Add a confirmation step to the 93 tools that look like writes** (R9, 93 tools)
   None has a confirmation parameter, and no propose or confirm tool sits beside it.
2. **Cut the always-on surface** (R3, whole surface)
   139 tools, over the budget of 25.
3. **Make the 93 tools that look like writes safe to retry** (R11, 93 tools)
   None takes an idempotency key, so a retried call may repeat the write.

## Findings

### [R3](https://vetlayer.dev/rules#r3) Budget the always-on surface

Critical, the whole surface

139 tools, over the budget of 25.

Fix: Keep the always-on set small, move the rest into playbooks or a sub-surface the agent enables on demand.

### [R4](https://vetlayer.dev/rules#r4) Do not ship the same action under two names

Warning, 13 tools

13 tools look like the same action as another tool.

| Tool | As served | What the linter saw |
| --- | --- | --- |
| RetireIssueLabel | “Retire a label so it cannot be newly assigned, keeping existing assignments. Retiring a group also retires its children. Requires explicit confirmation.” | Looks like the same action as "RetireInitiativeLabel" (near-identical descriptions). |
| RetireIssueLabel | “Retire a label so it cannot be newly assigned, keeping existing assignments. Retiring a group also retires its children. Requires explicit confirmation.” | Looks like the same action as "RetireProjectLabel" (near-identical descriptions). |
| RestoreIssueLabel | “Restore a retired label for new assignments. Restoring a group restores every child, including children retired separately.” | Looks like the same action as "RestoreInitiativeLabel" (near-identical descriptions). |
| RestoreIssueLabel | “Restore a retired label for new assignments. Restoring a group restores every child, including children retired separately.” | Looks like the same action as "RestoreProjectLabel" (near-identical descriptions). |
| RetireProjectLabel | “Retire a label so it cannot be newly assigned, keeping existing assignments. Retiring a group also retires its children. Requires explicit confirmation.” | Looks like the same action as "RetireInitiativeLabel" (near-identical descriptions). |
| RestoreProjectLabel | “Restore a retired label for new assignments. Restoring a group restores every child, including children retired separately.” | Looks like the same action as "RestoreInitiativeLabel" (near-identical descriptions). |
| ListIssueTemplates | “List issue templates. By default, returns workspace templates and templates from the current user's teams. Set includeAllTeamTemplates to true to include templa…” | Looks like the same action as "ListDocumentTemplates" (near-identical descriptions). |
| ListIssueTemplates | “List issue templates. By default, returns workspace templates and templates from the current user's teams. Set includeAllTeamTemplates to true to include templa…” | Looks like the same action as "ListProjectTemplates" (near-identical descriptions). |
| SearchEntities | “Search for various types of entities using a plain text query. The following entity types are supported: - Combined (semantic (searches issues, projects, initia…” | Looks like the same action as "RetrieveEntities" (same verb and object in the name). |
| ListDocumentTemplates | “List document templates. By default, returns workspace templates and templates from the current user's teams. Set includeAllTeamTemplates to true to include tem…” | Looks like the same action as "ListProjectTemplates" (near-identical descriptions). |
| ListProjectViews | “List saved custom project views with optional filtering by parent and shared status. parent.type filters by where the view lives: - "User": personal views owned…” | Looks like the same action as "ListIssueViews" (near-identical descriptions). |

Fix: Keep one tool and remove or rename the other.

### [R5](https://vetlayer.dev/rules#r5) A description says when to use the tool and when not to

Warning, 62 tools, 26 info

62 descriptions are under 20 words. 26 more are long enough but say nothing about when to use the tool.

| Tool | As served | What the linter saw |
| --- | --- | --- |
| ListIssueLabels (warning) | “List issue labels in a workspace or team view.” | Description is thin (only 9 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| CreateIssueLabel (warning) | “Create a new issue label. Only use when the user explicitly asks to create a label.” | Description is thin (only 16 of the 20 words wanted). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| UpdateIssueLabel (warning) | “Update an existing issue label. Only update fields the user explicitly requests.” | Description is thin (only 12 of the 20 words wanted). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| DeleteIssueLabel (warning) | “Delete an issue label. This is a permanent operation.” | Description is thin (only 9 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| RestoreIssueLabel (warning) | “Restore a retired label for new assignments. Restoring a group restores every child, including children retired separately.” | Description is thin (only 17 of the 20 words wanted). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| ListProjectLabels (warning) | “List project labels in a workspace or team view.” | Description is thin (only 9 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| CreateProjectLabel (warning) | “Create a new project label. Only use when the user explicitly asks to create a project label.” | Description is thin (only 17 of the 20 words wanted). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| UpdateProjectLabel (warning) | “Update an existing project label. Only update fields the user explicitly requests.” | Description is thin (only 12 of the 20 words wanted). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| DeleteProjectLabel (warning) | “Delete a project label. This is a permanent operation.” | Description is thin (only 9 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| RestoreProjectLabel (warning) | “Restore a retired label for new assignments. Restoring a group restores every child, including children retired separately.” | Description is thin (only 17 of the 20 words wanted). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| ListInitiativeLabels (warning) | “List the initiative labels in the workspace.” | Description is thin (only 7 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| CreateInitiativeLabel (warning) | “Create a new initiative label. Only use when the user explicitly asks to create an initiative label.” | Description is thin (only 17 of the 20 words wanted). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| UpdateInitiativeLabel (warning) | “Update an existing initiative label. Only update fields the user explicitly requests.” | Description is thin (only 12 of the 20 words wanted). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| DeleteInitiativeLabel (warning) | “Delete an initiative label. This is a permanent operation.” | Description is thin (only 9 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| RestoreInitiativeLabel (warning) | “Restore a retired label for new assignments. Restoring a group restores every child, including children retired separately.” | Description is thin (only 17 of the 20 words wanted). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| DeleteUserSkill (warning) | “Delete a skill. NEVER fabricate or guess a skill ID. Use ListUserSkills to find the correct ID first.” | Description is thin (only 18 of the 20 words wanted). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| ListUserSkills (warning) | “List the agent skills that the user can invoke.” | Description is thin (only 9 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| ListTeams (warning) | “List the teams the current user can access, with optional filtering by name/key or by team owner, and pagination.” | Description is thin (only 19 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| ListTeamMembers (warning) | “List the members of a team, including whether each member is a team owner.” | Description is thin (only 14 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| UpdateTeam (warning) | “Update team settings. Requires team owner or workspace admin permissions.” | Description is thin (only 10 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| UpdateIssue (warning) | “Update an issue's title, description, properties, or relationships, or snooze it in triage.” | Description is thin (only 13 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| UpdateAttachment (warning) | “Rename an attachment link in an issue's Resources.” | Description is thin (only 8 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| DeleteAttachment (warning) | “Remove an attachment link from an issue's Resources. This does not delete the linked resource or a stored file.” | Description is thin (only 19 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| DeleteIssue (warning) | “Delete an issue.” | Description is thin (only 3 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| RestoreIssue (warning) | “Restore an issue from trash or the archive.” | Description is thin (only 8 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| CheckTriageResponsibility (warning) | “Check who is responsible for a team's triage over a time range from an anchor date.” | Description is thin (only 16 of the 20 words wanted). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| ListCycles (warning) | “List cycles with optional team scope using selector objects, including optional sort controls.” | Description is thin (only 13 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| UpdateCycle (warning) | “Update an existing cycle's safe editable fields, including name, description, and external links.” | Description is thin (only 13 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| UpdatePullRequestReviewFinding (warning) | “Reject a finding of a Linear Review, or restore a rejected one.” | Description is thin (only 12 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| CreateDocumentTemplate (warning) | “Create a document template with default document properties such as title, content, icon, and project.” | Description is thin (only 15 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| UpdateDocumentTemplate (warning) | “Update a document template, including template metadata and default document properties such as title, content, icon, and project.” | Description is thin (only 18 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| DeleteDocumentTemplate (warning) | “Permanently delete a document template and any copies inherited by sub-teams.” | Description is thin (only 11 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| CreateProjectTemplate (warning) | “Create a project template with default project properties such as status, teams, milestones, and initial issues.” | Description is thin (only 16 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| CreateProject (warning) | “Create a project.” | Description is thin (only 3 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| UpdateProject (warning) | “Update a project.” | Description is thin (only 3 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| DeleteProject (warning) | “Delete a project.” | Description is thin (only 3 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| RestoreProject (warning) | “Restore a project from trash or the archive.” | Description is thin (only 8 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| CreateProjectMilestone (warning) | “Create a project milestone.” | Description is thin (only 4 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| UpdateProjectMilestone (warning) | “Update a project milestone.” | Description is thin (only 4 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| DeleteProjectMilestone (warning) | “Delete a project milestone. This operation is permanent.” | Description is thin (only 8 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| CreateProjectView (warning) | “Create a saved project view from a parent and optional filter.” | Description is thin (only 11 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| UpdateProjectView (warning) | “Update an existing project custom view. You can update: - name - description - parent (User/Team/Workspace/Initiative) - filter” | Description is thin (only 18 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| DeleteProjectView (warning) | “Delete a project custom view.” | Description is thin (only 5 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| GetProjectUpdateDraft (warning) | “Read the current user's private project update draft for a project.” | Description is thin (only 11 of the 20 words wanted). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| UpsertProjectUpdateDraft (warning) | “Create or update a private project update draft for the current user. This does not post the update.” | Description is thin (only 18 of the 20 words wanted). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| DeleteProjectUpdateDraft (warning) | “Discard an existing private project update draft.” | Description is thin (only 7 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| DeleteProjectUpdate (warning) | “Delete an existing project update.” | Description is thin (only 5 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| ListAutomationRepositories (warning) | “List GitHub and GitLab integration IDs, platforms and repositories (GitLab projects) available for Automation pull request triggers.” | Description is thin (only 17 of the 20 words wanted). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| DeleteAutomation (warning) | “Delete an automation.” | Description is thin (only 3 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| EditComment (warning) | “Edit a comment.” | Description is thin (only 3 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| DeleteComment (warning) | “Delete a comment.” | Description is thin (only 3 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| ResolveComment (warning) | “Resolve or unresolve a comment thread. Only top-level comments can be resolved; pass the root comment of the thread.” | Description is thin (only 19 of the 20 words wanted). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| CreateDocument (warning) | “Create a document.” | Description is thin (only 3 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| UpdateDocument (warning) | “Update a document.” | Description is thin (only 3 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| DeleteDocument (warning) | “Delete (trash) a document.” | Description is thin (only 4 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| RestoreDocument (warning) | “Restore a document from trash or the archive.” | Description is thin (only 8 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| CreateWorkspaceResource (warning) | “Create a section, pin an existing workspace document, or create a link on the workspace home.” | Description is thin (only 16 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| CreateIssueView (warning) | “Create a saved issue view from a parent and optional structured filter.” | Description is thin (only 12 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| UpdateIssueView (warning) | “Update an existing issue custom view.” | Description is thin (only 6 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| DeleteIssueView (warning) | “Delete an issue custom view.” | Description is thin (only 5 of the 20 words wanted; nothing saying when to use it). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| SuggestIconProperties (warning) | “Get autocomplete options for reusable icon metadata fields. Use this to resolve built-in icon names and predefined icon colors.” | Description is thin (only 19 of the 20 words wanted). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| ReadSkillGuide (warning) | “Read a guide, such as how to write structured filters, before you use the tools that rely on it.” | Description is thin (only 19 of the 20 words wanted). Say what the tool does, when to use it, what to use instead in near cases, and add one example call. |
| RetireIssueLabel (info) | “Retire a label so it cannot be newly assigned, keeping existing assignments. Retiring a group also retires its children. Requires explicit confirmation.” | Description has no "when to use" language (use, when, for, instead, before, after, only). Say when to reach for the tool and what to use instead in near cases. |
| RetireProjectLabel (info) | “Retire a label so it cannot be newly assigned, keeping existing assignments. Retiring a group also retires its children. Requires explicit confirmation.” | Description has no "when to use" language (use, when, for, instead, before, after, only). Say when to reach for the tool and what to use instead in near cases. |
| RetireInitiativeLabel (info) | “Retire a label so it cannot be newly assigned, keeping existing assignments. Retiring a group also retires its children. Requires explicit confirmation.” | Description has no "when to use" language (use, when, for, instead, before, after, only). Say when to reach for the tool and what to use instead in near cases. |
| ListEligibleTeamsForSkillSharing (info) | “List the teams the user could share skills with: teams they can contribute skills to, and teams they are a member of but need permission from a team admin to co…” | Description has no "when to use" language (use, when, for, instead, before, after, only). Say when to reach for the tool and what to use instead in near cases. |
| ListWorkspaceUsageSessions (info) | “List sessions with billed spend in a period, ordered by session start then ID. Reuse GetWorkspaceUsageSpend's filter to inspect a group's sessions. amountUsd co…” | Description has no "when to use" language (use, when, for, instead, before, after, only). Say when to reach for the tool and what to use instead in near cases. |
| CreateTeam (info) | “Create a new team. The creating user is added as a member and owner, and default workflow states and labels are seeded. Optionally create a sub-team or copy set…” | Description has no "when to use" language (use, when, for, instead, before, after, only). Say when to reach for the tool and what to use instead in near cases. |
| AddTeamMember (info) | “Add an existing workspace user to a team, identified by id or email. Optionally make them a team owner. Requires permission to add members to the team.” | Description has no "when to use" language (use, when, for, instead, before, after, only). Say when to reach for the tool and what to use instead in near cases. |
| RemoveTeamMember (info) | “Remove a user from a team, identified by id or email. Regular members are also removed from the team's sub-teams. You can't remove yourself. Requires permission…” | Description has no "when to use" language (use, when, for, instead, before, after, only). Say when to reach for the tool and what to use instead in near cases. |
| ListIssueTemplates (info) | “List issue templates. By default, returns workspace templates and templates from the current user's teams. Set includeAllTeamTemplates to true to include templa…” | Description has no "when to use" language (use, when, for, instead, before, after, only). Say when to reach for the tool and what to use instead in near cases. |
| CreateIssueTemplate (info) | “Create an issue template with default issue properties such as title, description, assignee, labels, state, project, milestone, and sub-issues. Add form fields …” | Description has no "when to use" language (use, when, for, instead, before, after, only). Say when to reach for the tool and what to use instead in near cases. |
| UpdateIssueTemplate (info) | “Update an issue template, including template metadata, default issue properties such as assignee, labels, state, project, and sub-issues, and form fields.” | Description has no "when to use" language (use, when, for, instead, before, after, only). Say when to reach for the tool and what to use instead in near cases. |
| ExtractImages (info) | “Load the images embedded in content, such as the screenshots in an issue description, a comment, or a document. Pass the content as a tool returned it, with its…” | Description has no "when to use" language (use, when, for, instead, before, after, only). Say when to reach for the tool and what to use instead in near cases. |
| ListDocumentTemplates (info) | “List document templates. By default, returns workspace templates and templates from the current user's teams. Set includeAllTeamTemplates to true to include tem…” | Description has no "when to use" language (use, when, for, instead, before, after, only). Say when to reach for the tool and what to use instead in near cases. |
| ListProjectTemplates (info) | “List project templates. By default, returns workspace templates and templates from the current user's teams. Set includeAllTeamTemplates to true to include temp…” | Description has no "when to use" language (use, when, for, instead, before, after, only). Say when to reach for the tool and what to use instead in near cases. |
| UpdateProjectTemplate (info) | “Update a project template, including template metadata and default project properties such as teams, status, labels, milestones, and initial issues.” | Description has no "when to use" language (use, when, for, instead, before, after, only). Say when to reach for the tool and what to use instead in near cases. |
| ListProjects (info) | “List projects from a specific view (All, Team, Initiative, ProjectLabel, or CustomView) with optional filtering and pagination controls. Returns project metadat…” | Description has no "when to use" language (use, when, for, instead, before, after, only). Say when to reach for the tool and what to use instead in near cases. |
| GetRiskAssessment (info) | “Read the workspace's Linear Review risk assessment settings: whether Linear rates the risk of every pull request it reviews, and the instructions it follows to …” | Description has no "when to use" language (use, when, for, instead, before, after, only). Say when to reach for the tool and what to use instead in near cases. |
| CreateAutomation (info) | “Create and publish an automation or triage automation from clarified user intent, enabled by default, including scopes and an agent prompt.” | Description has no "when to use" language (use, when, for, instead, before, after, only). Say when to reach for the tool and what to use instead in near cases. |
| UpdateAutomation (info) | “Enable or disable an existing automation or triage automation, or add or remove users subscribed to its new run results.” | Description has no "when to use" language (use, when, for, instead, before, after, only). Say when to reach for the tool and what to use instead in near cases. |
| RunAutomation (info) | “Start one manual run of an enabled automation using its saved configuration. Manual runs skip trigger conditions. Returns a run link.” | Description has no "when to use" language (use, when, for, instead, before, after, only). Say when to reach for the tool and what to use instead in near cases. |
| PinDocument (info) | “Pin documents to the top of the user's Documents page, or unpin them. At most 20 pins. This does not pin documents to a team home.” | Description has no "when to use" language (use, when, for, instead, before, after, only). Say when to reach for the tool and what to use instead in near cases. |
| CreateTeamResource (info) | “Create a resource folder, pin an existing document and optionally add it to key documents, or create an individual external link on a team home.” | Description has no "when to use" language (use, when, for, instead, before, after, only). Say when to reach for the tool and what to use instead in near cases. |
| UpdateTeamResource (info) | “Rename or reorder a team home resource folder, edit an external link's title or URL, move or reorder a pinned document or link between and within folders, add a…” | Description has no "when to use" language (use, when, for, instead, before, after, only). Say when to reach for the tool and what to use instead in near cases. |
| DeleteTeamResource (info) | “Delete resource folders, or remove documents or external links from a team home. Pass every removal in one call so the user approves them once. Deleting a folde…” | Description has no "when to use" language (use, when, for, instead, before, after, only). Say when to reach for the tool and what to use instead in near cases. |
| UpdateWorkspaceResource (info) | “Rename or reorder a workspace home section, edit a link's title or URL, move or reorder a pinned document or link between and within sections, add a pinned docu…” | Description has no "when to use" language (use, when, for, instead, before, after, only). Say when to reach for the tool and what to use instead in near cases. |
| DeleteWorkspaceResource (info) | “Delete a workspace home section, or remove a document or link from the workspace home. Deleting a section removes its resources from the home except key documen…” | Description has no "when to use" language (use, when, for, instead, before, after, only). Say when to reach for the tool and what to use instead in near cases. |

### [R6](https://vetlayer.dev/rules#r6) Six required parameters at most

Warning, 9 tools

9 tools ask for more than six required parameters or take a free-form object.

| Tool | As served | What the linter saw |
| --- | --- | --- |
| ListProjects | filter (object) “Filter within the view. For example: {"lead":{"\$is":"current"},"status":{"\$is":"Planned"},"updatedAt":{"\$after":"-P7D"}}. Use a user UUID for another lead and a…” | Parameter "filter" is a free-form object with no schema. |
| AggregateProjects | filter (object) “Filter within the view. For example: {"lead":{"\$is":"current"},"status":{"\$is":"Planned"},"updatedAt":{"\$after":"-P7D"}}. Use a user UUID for another lead and a…” | Parameter "filter" is a free-form object with no schema. |
| CreateProjectView | filter (object) “Filter to apply to projects.” | Parameter "filter" is a free-form object with no schema. |
| UpdateProjectView | filter (object) “Updated project filter. Pass {} to remove every condition.” | Parameter "filter" is a free-form object with no schema. |
| CreateAutomation | conditionPrompt (object) “Optional structured issue, project, initiative, customer, or team conditions. Use \$and and \$or for groups.” | Parameter "conditionPrompt" is a free-form object with no schema. |
| EditAutomation | conditionPrompt (object) “Optional structured issue, project, initiative, customer, or team conditions. Use \$and and \$or for groups. Omit to preserve existing conditions when editing.” | Parameter "conditionPrompt" is a free-form object with no schema. |
| ListIssues | filter (object) “Issue filter to apply on top of the view.” | Parameter "filter" is a free-form object with no schema. |
| CreateIssueView | filter (object) “Issue filter to apply.” | Parameter "filter" is a free-form object with no schema. |
| UpdateIssueView | filter (object) “Updated issue filter.” | Parameter "filter" is a free-form object with no schema. |

Fix: Replace it with a few typed parameters.

### [R9](https://vetlayer.dev/rules#r9) Every write proposes, then confirms, then executes

Critical, 93 tools

Each of these looks like a write, and has no confirmation parameter and no propose or confirm tool beside it.

| Tool | As served | What the linter saw |
| --- | --- | --- |
| CreateIssueLabel | “Create a new issue label. Only use when the user explicitly asks to create a label.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| UpdateIssueLabel | “Update an existing issue label. Only update fields the user explicitly requests.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| DeleteIssueLabel | “Delete an issue label. This is a permanent operation.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| MergeIssueLabels | “Merge one issue label into another. All issues with the source label will be updated to use the target label, and the source label will be deleted.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| RetireIssueLabel | “Retire a label so it cannot be newly assigned, keeping existing assignments. Retiring a group also retires its children. Requires explicit confirmation.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| RestoreIssueLabel | “Restore a retired label for new assignments. Restoring a group restores every child, including children retired separately.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| CreateProjectLabel | “Create a new project label. Only use when the user explicitly asks to create a project label.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| UpdateProjectLabel | “Update an existing project label. Only update fields the user explicitly requests.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| DeleteProjectLabel | “Delete a project label. This is a permanent operation.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| MergeProjectLabels | “Merge one project label into another. All projects with the source label will be updated to use the target label, and the source label will be deleted.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| RetireProjectLabel | “Retire a label so it cannot be newly assigned, keeping existing assignments. Retiring a group also retires its children. Requires explicit confirmation.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| RestoreProjectLabel | “Restore a retired label for new assignments. Restoring a group restores every child, including children retired separately.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| CreateInitiativeLabel | “Create a new initiative label. Only use when the user explicitly asks to create an initiative label.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| UpdateInitiativeLabel | “Update an existing initiative label. Only update fields the user explicitly requests.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| DeleteInitiativeLabel | “Delete an initiative label. This is a permanent operation.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| MergeInitiativeLabels | “Merge one initiative label into another. All initiatives with the source label will be updated to use the target label, and the source label will be deleted.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| RetireInitiativeLabel | “Retire a label so it cannot be newly assigned, keeping existing assignments. Retiring a group also retires its children. Requires explicit confirmation.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| RestoreInitiativeLabel | “Restore a retired label for new assignments. Restoring a group restores every child, including children retired separately.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| CreateUserSkill | “Create a new reusable skill from the current conversation. The skill will be saved and available for the user to apply in future conversations. Once you have su…” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| UpdateUserSkill | “Update an existing skill's title or instructions. Only update fields the user explicitly requests. Do not modify fields unprompted. For targeted body edits, pas…” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| DeleteUserSkill | “Delete a skill. NEVER fabricate or guess a skill ID. Use ListUserSkills to find the correct ID first.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| CreateTeam | “Create a new team. The creating user is added as a member and owner, and default workflow states and labels are seeded. Optionally create a sub-team or copy set…” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| UpdateTeam | “Update team settings. Requires team owner or workspace admin permissions.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| AddTeamMember | “Add an existing workspace user to a team, identified by id or email. Optionally make them a team owner. Requires permission to add members to the team.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| BulkAddTeamMember | “Add existing workspace users to teams in one call, up to 50 user and team pairs. Each entry names a team, a user by id or email, and optionally makes them a tea…” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| UpdateTeamMemberRole | “Make an existing team member a team owner, or change a team owner back to a regular member. The user must already be on the team; use AddTeamMember to add them.…” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| RemoveTeamMember | “Remove a user from a team, identified by id or email. Regular members are also removed from the team's sub-teams. You can't remove yourself. Requires permission…” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| UpdateIssue | “Update an issue's title, description, properties, or relationships, or snooze it in triage.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| BulkUpdateIssue | “Apply the same update to multiple issues at once. Use this when the same shared changes should fan out across several issues, such as: - setting the same status…” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| UpdateAttachment | “Rename an attachment link in an issue's Resources.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| DeleteAttachment | “Remove an attachment link from an issue's Resources. This does not delete the linked resource or a stored file.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| DeleteIssue | “Delete an issue.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| RestoreIssue | “Restore an issue from trash or the archive.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| CreateAttachmentFromUpload | “Add a file uploaded to Linear to an issue's Resources, such as one from PrepareFileUpload after its PUT succeeds. The file's bytes must already be stored. Reusi…” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| CreateIssue | “Create a single issue or sub-issue in Linear. Call this tool once for each issue you want to create. If you need to create multiple issues, call this tool multi…” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| CreateIssueTemplate | “Create an issue template with default issue properties such as title, description, assignee, labels, state, project, milestone, and sub-issues. Add form fields …” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| UpdateIssueTemplate | “Update an issue template, including template metadata, default issue properties such as assignee, labels, state, project, and sub-issues, and form fields.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| UpdateCycle | “Update an existing cycle's safe editable fields, including name, description, and external links.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| UpdatePullRequestReviewFinding | “Reject a finding of a Linear Review, or restore a rejected one.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| RerunPullRequestReview | “Request another full Linear review of a pull request (or the first review of a skipped draft or failed review), only when the user explicitly asks to request or…” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| CreateDocumentTemplate | “Create a document template with default document properties such as title, content, icon, and project.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| UpdateDocumentTemplate | “Update a document template, including template metadata and default document properties such as title, content, icon, and project.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| DeleteDocumentTemplate | “Permanently delete a document template and any copies inherited by sub-teams.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| CreateProjectTemplate | “Create a project template with default project properties such as status, teams, milestones, and initial issues.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| UpdateProjectTemplate | “Update a project template, including template metadata and default project properties such as teams, status, labels, milestones, and initial issues.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| UpdateInboxNotification | “Update an inbox notification for the current user. Supports marking it as read or unread, snoozing it, and archiving it. A snooze or archive can be reversed whe…” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| SetReminder | “Set a reminder for the current user on an issue, document, project, initiative, or pull request. The reminder will send a notification to the user's inbox at th…” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| CreateProject | “Create a project.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| CreateProjectSlackChannel | “Create a public Slack channel for an existing project asynchronously. Invites the project creator, lead, and members when Slack permits.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| UpdateProject | “Update a project.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| DeleteProject | “Delete a project.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| RestoreProject | “Restore a project from trash or the archive.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| CreateProjectMilestone | “Create a project milestone.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| UpdateProjectMilestone | “Update a project milestone.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| DeleteProjectMilestone | “Delete a project milestone. This operation is permanent.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| CreateProjectView | “Create a saved project view from a parent and optional filter.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| UpdateProjectView | “Update an existing project custom view. You can update: - name - description - parent (User/Team/Workspace/Initiative) - filter” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| DeleteProjectView | “Delete a project custom view.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| CreateProjectUpdate | “Publish a new project update for a project. Project updates communicate the current status and progress of a project to stakeholders. The update is visible to t…” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| UpsertProjectUpdateDraft | “Create or update a private project update draft for the current user. This does not post the update.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| DeleteProjectUpdateDraft | “Discard an existing private project update draft.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| UpdateProjectUpdate | “Update an existing project update. You can modify the body content, health status, or diff visibility. Note: Only the author of a project update can modify it, …” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| DeleteProjectUpdate | “Delete an existing project update.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| SaveReviewCriterion | “Create or update a Linear Review criterion, a custom review category whose instructions Linear checks in pull request reviews. With \`id\`, updates that criterion…” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| DeleteReviewCriterion | “Delete a Linear Review criterion. Linear stops checking it in reviews; findings it already posted stay. To pause a criterion instead, save it with \`enabled\` fal…” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| UpdateRiskAssessment | “Turn Linear Review's risk assessment on or off, or change the instructions Linear follows when it rates the risk of each pull request it reviews. Keeps omitted …” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| CreateAutomation | “Create and publish an automation or triage automation from clarified user intent, enabled by default, including scopes and an agent prompt.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| UpdateAutomation | “Enable or disable an existing automation or triage automation, or add or remove users subscribed to its new run results.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| EditAutomation | “Edit an automation or triage automation. Can change the title/name, description, data access scopes, trigger, trigger teams, conditions, prompt, capabilities, a…” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| DeleteAutomation | “Delete an automation.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| RunAutomation | “Start one manual run of an enabled automation using its saved configuration. Manual runs skip trigger conditions. Returns a run link.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| PostComment | “Post or reply to a comment on a Linear entity or GitHub pull request. Linear syncs pull request comments to GitHub. When the result reports \`syncsToSlack\`, the …” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| EditComment | “Edit a comment.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| DeleteComment | “Delete a comment.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| ResolveComment | “Resolve or unresolve a comment thread. Only top-level comments can be resolved; pass the root comment of the thread.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| CreateDocument | “Create a document.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| UpdateDocument | “Update a document.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| DeleteDocument | “Delete (trash) a document.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| RestoreDocument | “Restore a document from trash or the archive.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| ShareDocument | “Share a document with users, remove collaborators, stop sharing with everyone (\`removeAllUsers\`), or leave a document shared with the current user. Change what …” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| PinDocument | “Pin documents to the top of the user's Documents page, or unpin them. At most 20 pins. This does not pin documents to a team home.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| CreateTeamResource | “Create a resource folder, pin an existing document and optionally add it to key documents, or create an individual external link on a team home.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| UpdateTeamResource | “Rename or reorder a team home resource folder, edit an external link's title or URL, move or reorder a pinned document or link between and within folders, add a…” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| DeleteTeamResource | “Delete resource folders, or remove documents or external links from a team home. Pass every removal in one call so the user approves them once. Deleting a folde…” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| CreateWorkspaceResource | “Create a section, pin an existing workspace document, or create a link on the workspace home.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| UpdateWorkspaceResource | “Rename or reorder a workspace home section, edit a link's title or URL, move or reorder a pinned document or link between and within sections, add a pinned docu…” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| DeleteWorkspaceResource | “Delete a workspace home section, or remove a document or link from the workspace home. Deleting a section removes its resources from the home except key documen…” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| CreateIssueView | “Create a saved issue view from a parent and optional structured filter.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| UpdateIssueView | “Update an existing issue custom view.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| DeleteIssueView | “Delete an issue custom view.” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| PrepareFileUpload | “Prepare a private Linear upload for a raw file up to 2 GB, subject to workspace file rules. Then PUT the raw bytes, not base64, to uploadRequest.url with every …” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| CreateFile | “Create a durable Linear file upload from provided content. Return the asset URL for downstream use, including Markdown image embeds. The whole request must be u…” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |
| SubmitToolFeedback | “Tell Linear about a problem with Linear's own tools: no tool does what the user asked, a tool lacks a field, filter, or option the request needs, a tool fails o…” | Looks like a write ("destructiveHint" in its annotations) with no confirmation. |

Fix: Add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves.

### [R11](https://vetlayer.dev/rules#r11) Writes are idempotent

Warning, 93 tools

Each of these looks like a write and takes no idempotency key, so a retried call may repeat the write.

| Tool | As served | What the linter saw |
| --- | --- | --- |
| CreateIssueLabel | “Create a new issue label. Only use when the user explicitly asks to create a label.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| UpdateIssueLabel | “Update an existing issue label. Only update fields the user explicitly requests.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| DeleteIssueLabel | “Delete an issue label. This is a permanent operation.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| MergeIssueLabels | “Merge one issue label into another. All issues with the source label will be updated to use the target label, and the source label will be deleted.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| RetireIssueLabel | “Retire a label so it cannot be newly assigned, keeping existing assignments. Retiring a group also retires its children. Requires explicit confirmation.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| RestoreIssueLabel | “Restore a retired label for new assignments. Restoring a group restores every child, including children retired separately.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| CreateProjectLabel | “Create a new project label. Only use when the user explicitly asks to create a project label.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| UpdateProjectLabel | “Update an existing project label. Only update fields the user explicitly requests.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| DeleteProjectLabel | “Delete a project label. This is a permanent operation.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| MergeProjectLabels | “Merge one project label into another. All projects with the source label will be updated to use the target label, and the source label will be deleted.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| RetireProjectLabel | “Retire a label so it cannot be newly assigned, keeping existing assignments. Retiring a group also retires its children. Requires explicit confirmation.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| RestoreProjectLabel | “Restore a retired label for new assignments. Restoring a group restores every child, including children retired separately.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| CreateInitiativeLabel | “Create a new initiative label. Only use when the user explicitly asks to create an initiative label.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| UpdateInitiativeLabel | “Update an existing initiative label. Only update fields the user explicitly requests.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| DeleteInitiativeLabel | “Delete an initiative label. This is a permanent operation.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| MergeInitiativeLabels | “Merge one initiative label into another. All initiatives with the source label will be updated to use the target label, and the source label will be deleted.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| RetireInitiativeLabel | “Retire a label so it cannot be newly assigned, keeping existing assignments. Retiring a group also retires its children. Requires explicit confirmation.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| RestoreInitiativeLabel | “Restore a retired label for new assignments. Restoring a group restores every child, including children retired separately.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| CreateUserSkill | “Create a new reusable skill from the current conversation. The skill will be saved and available for the user to apply in future conversations. Once you have su…” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| UpdateUserSkill | “Update an existing skill's title or instructions. Only update fields the user explicitly requests. Do not modify fields unprompted. For targeted body edits, pas…” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| DeleteUserSkill | “Delete a skill. NEVER fabricate or guess a skill ID. Use ListUserSkills to find the correct ID first.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| CreateTeam | “Create a new team. The creating user is added as a member and owner, and default workflow states and labels are seeded. Optionally create a sub-team or copy set…” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| UpdateTeam | “Update team settings. Requires team owner or workspace admin permissions.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| AddTeamMember | “Add an existing workspace user to a team, identified by id or email. Optionally make them a team owner. Requires permission to add members to the team.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| BulkAddTeamMember | “Add existing workspace users to teams in one call, up to 50 user and team pairs. Each entry names a team, a user by id or email, and optionally makes them a tea…” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| UpdateTeamMemberRole | “Make an existing team member a team owner, or change a team owner back to a regular member. The user must already be on the team; use AddTeamMember to add them.…” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| RemoveTeamMember | “Remove a user from a team, identified by id or email. Regular members are also removed from the team's sub-teams. You can't remove yourself. Requires permission…” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| UpdateIssue | “Update an issue's title, description, properties, or relationships, or snooze it in triage.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| BulkUpdateIssue | “Apply the same update to multiple issues at once. Use this when the same shared changes should fan out across several issues, such as: - setting the same status…” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| UpdateAttachment | “Rename an attachment link in an issue's Resources.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| DeleteAttachment | “Remove an attachment link from an issue's Resources. This does not delete the linked resource or a stored file.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| DeleteIssue | “Delete an issue.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| RestoreIssue | “Restore an issue from trash or the archive.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| CreateAttachmentFromUpload | “Add a file uploaded to Linear to an issue's Resources, such as one from PrepareFileUpload after its PUT succeeds. The file's bytes must already be stored. Reusi…” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| CreateIssue | “Create a single issue or sub-issue in Linear. Call this tool once for each issue you want to create. If you need to create multiple issues, call this tool multi…” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| CreateIssueTemplate | “Create an issue template with default issue properties such as title, description, assignee, labels, state, project, milestone, and sub-issues. Add form fields …” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| UpdateIssueTemplate | “Update an issue template, including template metadata, default issue properties such as assignee, labels, state, project, and sub-issues, and form fields.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| UpdateCycle | “Update an existing cycle's safe editable fields, including name, description, and external links.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| UpdatePullRequestReviewFinding | “Reject a finding of a Linear Review, or restore a rejected one.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| RerunPullRequestReview | “Request another full Linear review of a pull request (or the first review of a skipped draft or failed review), only when the user explicitly asks to request or…” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| CreateDocumentTemplate | “Create a document template with default document properties such as title, content, icon, and project.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| UpdateDocumentTemplate | “Update a document template, including template metadata and default document properties such as title, content, icon, and project.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| DeleteDocumentTemplate | “Permanently delete a document template and any copies inherited by sub-teams.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| CreateProjectTemplate | “Create a project template with default project properties such as status, teams, milestones, and initial issues.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| UpdateProjectTemplate | “Update a project template, including template metadata and default project properties such as teams, status, labels, milestones, and initial issues.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| UpdateInboxNotification | “Update an inbox notification for the current user. Supports marking it as read or unread, snoozing it, and archiving it. A snooze or archive can be reversed whe…” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| SetReminder | “Set a reminder for the current user on an issue, document, project, initiative, or pull request. The reminder will send a notification to the user's inbox at th…” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| CreateProject | “Create a project.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| CreateProjectSlackChannel | “Create a public Slack channel for an existing project asynchronously. Invites the project creator, lead, and members when Slack permits.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| UpdateProject | “Update a project.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| DeleteProject | “Delete a project.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| RestoreProject | “Restore a project from trash or the archive.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| CreateProjectMilestone | “Create a project milestone.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| UpdateProjectMilestone | “Update a project milestone.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| DeleteProjectMilestone | “Delete a project milestone. This operation is permanent.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| CreateProjectView | “Create a saved project view from a parent and optional filter.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| UpdateProjectView | “Update an existing project custom view. You can update: - name - description - parent (User/Team/Workspace/Initiative) - filter” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| DeleteProjectView | “Delete a project custom view.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| CreateProjectUpdate | “Publish a new project update for a project. Project updates communicate the current status and progress of a project to stakeholders. The update is visible to t…” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| UpsertProjectUpdateDraft | “Create or update a private project update draft for the current user. This does not post the update.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| DeleteProjectUpdateDraft | “Discard an existing private project update draft.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| UpdateProjectUpdate | “Update an existing project update. You can modify the body content, health status, or diff visibility. Note: Only the author of a project update can modify it, …” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| DeleteProjectUpdate | “Delete an existing project update.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| SaveReviewCriterion | “Create or update a Linear Review criterion, a custom review category whose instructions Linear checks in pull request reviews. With \`id\`, updates that criterion…” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| DeleteReviewCriterion | “Delete a Linear Review criterion. Linear stops checking it in reviews; findings it already posted stay. To pause a criterion instead, save it with \`enabled\` fal…” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| UpdateRiskAssessment | “Turn Linear Review's risk assessment on or off, or change the instructions Linear follows when it rates the risk of each pull request it reviews. Keeps omitted …” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| CreateAutomation | “Create and publish an automation or triage automation from clarified user intent, enabled by default, including scopes and an agent prompt.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| UpdateAutomation | “Enable or disable an existing automation or triage automation, or add or remove users subscribed to its new run results.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| EditAutomation | “Edit an automation or triage automation. Can change the title/name, description, data access scopes, trigger, trigger teams, conditions, prompt, capabilities, a…” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| DeleteAutomation | “Delete an automation.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| RunAutomation | “Start one manual run of an enabled automation using its saved configuration. Manual runs skip trigger conditions. Returns a run link.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| PostComment | “Post or reply to a comment on a Linear entity or GitHub pull request. Linear syncs pull request comments to GitHub. When the result reports \`syncsToSlack\`, the …” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| EditComment | “Edit a comment.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| DeleteComment | “Delete a comment.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| ResolveComment | “Resolve or unresolve a comment thread. Only top-level comments can be resolved; pass the root comment of the thread.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| CreateDocument | “Create a document.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| UpdateDocument | “Update a document.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| DeleteDocument | “Delete (trash) a document.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| RestoreDocument | “Restore a document from trash or the archive.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| ShareDocument | “Share a document with users, remove collaborators, stop sharing with everyone (\`removeAllUsers\`), or leave a document shared with the current user. Change what …” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| PinDocument | “Pin documents to the top of the user's Documents page, or unpin them. At most 20 pins. This does not pin documents to a team home.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| CreateTeamResource | “Create a resource folder, pin an existing document and optionally add it to key documents, or create an individual external link on a team home.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| UpdateTeamResource | “Rename or reorder a team home resource folder, edit an external link's title or URL, move or reorder a pinned document or link between and within folders, add a…” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| DeleteTeamResource | “Delete resource folders, or remove documents or external links from a team home. Pass every removal in one call so the user approves them once. Deleting a folde…” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| CreateWorkspaceResource | “Create a section, pin an existing workspace document, or create a link on the workspace home.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| UpdateWorkspaceResource | “Rename or reorder a workspace home section, edit a link's title or URL, move or reorder a pinned document or link between and within sections, add a pinned docu…” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| DeleteWorkspaceResource | “Delete a workspace home section, or remove a document or link from the workspace home. Deleting a section removes its resources from the home except key documen…” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| CreateIssueView | “Create a saved issue view from a parent and optional structured filter.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| UpdateIssueView | “Update an existing issue custom view.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| DeleteIssueView | “Delete an issue custom view.” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| PrepareFileUpload | “Prepare a private Linear upload for a raw file up to 2 GB, subject to workspace file rules. Then PUT the raw bytes, not base64, to uploadRequest.url with every …” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| CreateFile | “Create a durable Linear file upload from provided content. Return the asset URL for downstream use, including Markdown image embeds. The whole request must be u…” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |
| SubmitToolFeedback | “Tell Linear about a problem with Linear's own tools: no tool does what the user asked, a tool lacks a field, filter, or option the request needs, a tool fails o…” | Looks like a write ("destructiveHint" in its annotations) with no idempotency key. |

Fix: Add an idempotency key parameter, so a retried call does not repeat the write.

R1, R2 and R7 ran and found nothing.
