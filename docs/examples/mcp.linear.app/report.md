# linear-agent 0.1.0

139 tools, 295 findings (94 critical, 175 warning, 26 info)

## Findings

| Rule | Severity | Tool | Message |
| --- | --- | --- | --- |
| [R3](https://vetlayer.dev/rules#r3) | critical | - | 139 tools, over the budget of 25: agents choose worse and context fills as tools grow; keep the always-on set small, move the rest into playbooks or a sub-surface the agent enables on demand |
| [R9](https://vetlayer.dev/rules#r9) | critical | AddTeamMember | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | BulkAddTeamMember | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | BulkUpdateIssue | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | CreateAttachmentFromUpload | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | CreateAutomation | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | CreateDocument | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | CreateDocumentTemplate | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | CreateFile | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | CreateInitiativeLabel | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | CreateIssue | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | CreateIssueLabel | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | CreateIssueTemplate | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | CreateIssueView | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | CreateProject | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | CreateProjectLabel | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | CreateProjectMilestone | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | CreateProjectSlackChannel | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | CreateProjectTemplate | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | CreateProjectUpdate | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | CreateProjectView | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | CreateTeam | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | CreateTeamResource | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | CreateUserSkill | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | CreateWorkspaceResource | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | DeleteAttachment | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | DeleteAutomation | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | DeleteComment | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | DeleteDocument | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | DeleteDocumentTemplate | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | DeleteInitiativeLabel | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | DeleteIssue | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | DeleteIssueLabel | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | DeleteIssueView | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | DeleteProject | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | DeleteProjectLabel | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | DeleteProjectMilestone | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | DeleteProjectUpdate | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | DeleteProjectUpdateDraft | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | DeleteProjectView | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | DeleteReviewCriterion | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | DeleteTeamResource | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | DeleteUserSkill | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | DeleteWorkspaceResource | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | EditAutomation | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | EditComment | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | MergeInitiativeLabels | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | MergeIssueLabels | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | MergeProjectLabels | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | PinDocument | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | PostComment | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | PrepareFileUpload | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | RemoveTeamMember | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | RerunPullRequestReview | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | ResolveComment | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | RestoreDocument | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | RestoreInitiativeLabel | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | RestoreIssue | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | RestoreIssueLabel | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | RestoreProject | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | RestoreProjectLabel | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | RetireInitiativeLabel | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | RetireIssueLabel | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | RetireProjectLabel | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | RunAutomation | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | SaveReviewCriterion | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | SetReminder | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | ShareDocument | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | SubmitToolFeedback | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | UpdateAttachment | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | UpdateAutomation | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | UpdateCycle | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | UpdateDocument | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | UpdateDocumentTemplate | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | UpdateInboxNotification | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | UpdateInitiativeLabel | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | UpdateIssue | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | UpdateIssueLabel | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | UpdateIssueTemplate | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | UpdateIssueView | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | UpdateProject | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | UpdateProjectLabel | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | UpdateProjectMilestone | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | UpdateProjectTemplate | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | UpdateProjectUpdate | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | UpdateProjectView | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | UpdatePullRequestReviewFinding | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | UpdateRiskAssessment | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | UpdateTeam | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | UpdateTeamMemberRole | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | UpdateTeamResource | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | UpdateUserSkill | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | UpdateWorkspaceResource | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R9](https://vetlayer.dev/rules#r9) | critical | UpsertProjectUpdateDraft | looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves |
| [R11](https://vetlayer.dev/rules#r11) | warning | AddTeamMember | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R6](https://vetlayer.dev/rules#r6) | warning | AggregateProjects | parameter "filter" is a free-form object with no schema: replace it with a few typed parameters |
| [R11](https://vetlayer.dev/rules#r11) | warning | BulkAddTeamMember | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | BulkUpdateIssue | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | CheckTriageResponsibility | description is thin (only 16 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | CreateAttachmentFromUpload | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R6](https://vetlayer.dev/rules#r6) | warning | CreateAutomation | parameter "conditionPrompt" is a free-form object with no schema: replace it with a few typed parameters |
| [R11](https://vetlayer.dev/rules#r11) | warning | CreateAutomation | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | CreateDocument | description is thin (only 3 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | CreateDocument | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | CreateDocumentTemplate | description is thin (only 15 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | CreateDocumentTemplate | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | CreateFile | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | CreateInitiativeLabel | description is thin (only 17 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | CreateInitiativeLabel | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | CreateIssue | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | CreateIssueLabel | description is thin (only 16 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | CreateIssueLabel | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | CreateIssueTemplate | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | CreateIssueView | description is thin (only 12 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R6](https://vetlayer.dev/rules#r6) | warning | CreateIssueView | parameter "filter" is a free-form object with no schema: replace it with a few typed parameters |
| [R11](https://vetlayer.dev/rules#r11) | warning | CreateIssueView | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | CreateProject | description is thin (only 3 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | CreateProject | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | CreateProjectLabel | description is thin (only 17 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | CreateProjectLabel | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | CreateProjectMilestone | description is thin (only 4 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | CreateProjectMilestone | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | CreateProjectSlackChannel | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | CreateProjectTemplate | description is thin (only 16 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | CreateProjectTemplate | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | CreateProjectUpdate | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | CreateProjectView | description is thin (only 11 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R6](https://vetlayer.dev/rules#r6) | warning | CreateProjectView | parameter "filter" is a free-form object with no schema: replace it with a few typed parameters |
| [R11](https://vetlayer.dev/rules#r11) | warning | CreateProjectView | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | CreateTeam | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | CreateTeamResource | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | CreateUserSkill | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | CreateWorkspaceResource | description is thin (only 16 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | CreateWorkspaceResource | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | DeleteAttachment | description is thin (only 19 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | DeleteAttachment | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | DeleteAutomation | description is thin (only 3 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | DeleteAutomation | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | DeleteComment | description is thin (only 3 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | DeleteComment | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | DeleteDocument | description is thin (only 4 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | DeleteDocument | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | DeleteDocumentTemplate | description is thin (only 11 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | DeleteDocumentTemplate | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | DeleteInitiativeLabel | description is thin (only 9 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | DeleteInitiativeLabel | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | DeleteIssue | description is thin (only 3 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | DeleteIssue | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | DeleteIssueLabel | description is thin (only 9 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | DeleteIssueLabel | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | DeleteIssueView | description is thin (only 5 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | DeleteIssueView | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | DeleteProject | description is thin (only 3 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | DeleteProject | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | DeleteProjectLabel | description is thin (only 9 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | DeleteProjectLabel | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | DeleteProjectMilestone | description is thin (only 8 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | DeleteProjectMilestone | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | DeleteProjectUpdate | description is thin (only 5 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | DeleteProjectUpdate | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | DeleteProjectUpdateDraft | description is thin (only 7 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | DeleteProjectUpdateDraft | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | DeleteProjectView | description is thin (only 5 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | DeleteProjectView | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | DeleteReviewCriterion | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | DeleteTeamResource | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | DeleteUserSkill | description is thin (only 18 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | DeleteUserSkill | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | DeleteWorkspaceResource | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R6](https://vetlayer.dev/rules#r6) | warning | EditAutomation | parameter "conditionPrompt" is a free-form object with no schema: replace it with a few typed parameters |
| [R11](https://vetlayer.dev/rules#r11) | warning | EditAutomation | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | EditComment | description is thin (only 3 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | EditComment | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | GetProjectUpdateDraft | description is thin (only 11 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R5](https://vetlayer.dev/rules#r5) | warning | ListAutomationRepositories | description is thin (only 17 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R5](https://vetlayer.dev/rules#r5) | warning | ListCycles | description is thin (only 13 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R4](https://vetlayer.dev/rules#r4) | warning | ListDocumentTemplates | same action as "ListProjectTemplates" (near-identical descriptions): keep one tool and remove or rename the other |
| [R5](https://vetlayer.dev/rules#r5) | warning | ListInitiativeLabels | description is thin (only 7 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R5](https://vetlayer.dev/rules#r5) | warning | ListIssueLabels | description is thin (only 9 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R4](https://vetlayer.dev/rules#r4) | warning | ListIssueTemplates | same action as "ListDocumentTemplates" (near-identical descriptions): keep one tool and remove or rename the other |
| [R4](https://vetlayer.dev/rules#r4) | warning | ListIssueTemplates | same action as "ListProjectTemplates" (near-identical descriptions): keep one tool and remove or rename the other |
| [R6](https://vetlayer.dev/rules#r6) | warning | ListIssues | parameter "filter" is a free-form object with no schema: replace it with a few typed parameters |
| [R5](https://vetlayer.dev/rules#r5) | warning | ListProjectLabels | description is thin (only 9 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R4](https://vetlayer.dev/rules#r4) | warning | ListProjectViews | same action as "ListIssueViews" (near-identical descriptions): keep one tool and remove or rename the other |
| [R6](https://vetlayer.dev/rules#r6) | warning | ListProjects | parameter "filter" is a free-form object with no schema: replace it with a few typed parameters |
| [R5](https://vetlayer.dev/rules#r5) | warning | ListTeamMembers | description is thin (only 14 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R5](https://vetlayer.dev/rules#r5) | warning | ListTeams | description is thin (only 19 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R5](https://vetlayer.dev/rules#r5) | warning | ListUserSkills | description is thin (only 9 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | MergeInitiativeLabels | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | MergeIssueLabels | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | MergeProjectLabels | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | PinDocument | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | PostComment | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | PrepareFileUpload | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | ReadSkillGuide | description is thin (only 19 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | RemoveTeamMember | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | RerunPullRequestReview | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | ResolveComment | description is thin (only 19 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | ResolveComment | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | RestoreDocument | description is thin (only 8 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | RestoreDocument | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | RestoreInitiativeLabel | description is thin (only 17 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | RestoreInitiativeLabel | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | RestoreIssue | description is thin (only 8 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | RestoreIssue | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R4](https://vetlayer.dev/rules#r4) | warning | RestoreIssueLabel | same action as "RestoreInitiativeLabel" (near-identical descriptions): keep one tool and remove or rename the other |
| [R4](https://vetlayer.dev/rules#r4) | warning | RestoreIssueLabel | same action as "RestoreProjectLabel" (near-identical descriptions): keep one tool and remove or rename the other |
| [R5](https://vetlayer.dev/rules#r5) | warning | RestoreIssueLabel | description is thin (only 17 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | RestoreIssueLabel | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | RestoreProject | description is thin (only 8 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | RestoreProject | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R4](https://vetlayer.dev/rules#r4) | warning | RestoreProjectLabel | same action as "RestoreInitiativeLabel" (near-identical descriptions): keep one tool and remove or rename the other |
| [R5](https://vetlayer.dev/rules#r5) | warning | RestoreProjectLabel | description is thin (only 17 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | RestoreProjectLabel | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | RetireInitiativeLabel | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R4](https://vetlayer.dev/rules#r4) | warning | RetireIssueLabel | same action as "RetireInitiativeLabel" (near-identical descriptions): keep one tool and remove or rename the other |
| [R4](https://vetlayer.dev/rules#r4) | warning | RetireIssueLabel | same action as "RetireProjectLabel" (near-identical descriptions): keep one tool and remove or rename the other |
| [R11](https://vetlayer.dev/rules#r11) | warning | RetireIssueLabel | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R4](https://vetlayer.dev/rules#r4) | warning | RetireProjectLabel | same action as "RetireInitiativeLabel" (near-identical descriptions): keep one tool and remove or rename the other |
| [R11](https://vetlayer.dev/rules#r11) | warning | RetireProjectLabel | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | RunAutomation | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | SaveReviewCriterion | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R4](https://vetlayer.dev/rules#r4) | warning | SearchEntities | same action as "RetrieveEntities" (same verb and object in the name): keep one tool and remove or rename the other |
| [R11](https://vetlayer.dev/rules#r11) | warning | SetReminder | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | ShareDocument | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | SubmitToolFeedback | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | SuggestIconProperties | description is thin (only 19 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R5](https://vetlayer.dev/rules#r5) | warning | UpdateAttachment | description is thin (only 8 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | UpdateAttachment | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | UpdateAutomation | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | UpdateCycle | description is thin (only 13 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | UpdateCycle | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | UpdateDocument | description is thin (only 3 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | UpdateDocument | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | UpdateDocumentTemplate | description is thin (only 18 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | UpdateDocumentTemplate | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | UpdateInboxNotification | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | UpdateInitiativeLabel | description is thin (only 12 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | UpdateInitiativeLabel | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | UpdateIssue | description is thin (only 13 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | UpdateIssue | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | UpdateIssueLabel | description is thin (only 12 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | UpdateIssueLabel | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | UpdateIssueTemplate | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | UpdateIssueView | description is thin (only 6 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R6](https://vetlayer.dev/rules#r6) | warning | UpdateIssueView | parameter "filter" is a free-form object with no schema: replace it with a few typed parameters |
| [R11](https://vetlayer.dev/rules#r11) | warning | UpdateIssueView | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | UpdateProject | description is thin (only 3 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | UpdateProject | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | UpdateProjectLabel | description is thin (only 12 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | UpdateProjectLabel | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | UpdateProjectMilestone | description is thin (only 4 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | UpdateProjectMilestone | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | UpdateProjectTemplate | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | UpdateProjectUpdate | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | UpdateProjectView | description is thin (only 18 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R6](https://vetlayer.dev/rules#r6) | warning | UpdateProjectView | parameter "filter" is a free-form object with no schema: replace it with a few typed parameters |
| [R11](https://vetlayer.dev/rules#r11) | warning | UpdateProjectView | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | UpdatePullRequestReviewFinding | description is thin (only 12 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | UpdatePullRequestReviewFinding | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | UpdateRiskAssessment | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | UpdateTeam | description is thin (only 10 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | UpdateTeam | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | UpdateTeamMemberRole | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | UpdateTeamResource | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | UpdateUserSkill | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R11](https://vetlayer.dev/rules#r11) | warning | UpdateWorkspaceResource | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | warning | UpsertProjectUpdateDraft | description is thin (only 18 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call |
| [R11](https://vetlayer.dev/rules#r11) | warning | UpsertProjectUpdateDraft | looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write |
| [R5](https://vetlayer.dev/rules#r5) | info | AddTeamMember | description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases |
| [R5](https://vetlayer.dev/rules#r5) | info | CreateAutomation | description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases |
| [R5](https://vetlayer.dev/rules#r5) | info | CreateIssueTemplate | description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases |
| [R5](https://vetlayer.dev/rules#r5) | info | CreateTeam | description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases |
| [R5](https://vetlayer.dev/rules#r5) | info | CreateTeamResource | description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases |
| [R5](https://vetlayer.dev/rules#r5) | info | DeleteTeamResource | description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases |
| [R5](https://vetlayer.dev/rules#r5) | info | DeleteWorkspaceResource | description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases |
| [R5](https://vetlayer.dev/rules#r5) | info | ExtractImages | description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases |
| [R5](https://vetlayer.dev/rules#r5) | info | GetRiskAssessment | description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases |
| [R5](https://vetlayer.dev/rules#r5) | info | ListDocumentTemplates | description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases |
| [R5](https://vetlayer.dev/rules#r5) | info | ListEligibleTeamsForSkillSharing | description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases |
| [R5](https://vetlayer.dev/rules#r5) | info | ListIssueTemplates | description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases |
| [R5](https://vetlayer.dev/rules#r5) | info | ListProjectTemplates | description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases |
| [R5](https://vetlayer.dev/rules#r5) | info | ListProjects | description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases |
| [R5](https://vetlayer.dev/rules#r5) | info | ListWorkspaceUsageSessions | description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases |
| [R5](https://vetlayer.dev/rules#r5) | info | PinDocument | description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases |
| [R5](https://vetlayer.dev/rules#r5) | info | RemoveTeamMember | description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases |
| [R5](https://vetlayer.dev/rules#r5) | info | RetireInitiativeLabel | description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases |
| [R5](https://vetlayer.dev/rules#r5) | info | RetireIssueLabel | description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases |
| [R5](https://vetlayer.dev/rules#r5) | info | RetireProjectLabel | description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases |
| [R5](https://vetlayer.dev/rules#r5) | info | RunAutomation | description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases |
| [R5](https://vetlayer.dev/rules#r5) | info | UpdateAutomation | description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases |
| [R5](https://vetlayer.dev/rules#r5) | info | UpdateIssueTemplate | description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases |
| [R5](https://vetlayer.dev/rules#r5) | info | UpdateProjectTemplate | description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases |
| [R5](https://vetlayer.dev/rules#r5) | info | UpdateTeamResource | description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases |
| [R5](https://vetlayer.dev/rules#r5) | info | UpdateWorkspaceResource | description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases |

## Tools

### Whole server

- R3 (critical): 139 tools, over the budget of 25: agents choose worse and context fills as tools grow; keep the always-on set small, move the rest into playbooks or a sub-surface the agent enables on demand

### ListIssueLabels

- R5 (warning): description is thin (only 9 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call

### CreateIssueLabel

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 16 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### UpdateIssueLabel

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 12 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### DeleteIssueLabel

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 9 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### MergeIssueLabels

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### RetireIssueLabel

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R4 (warning): same action as "RetireInitiativeLabel" (near-identical descriptions): keep one tool and remove or rename the other
- R4 (warning): same action as "RetireProjectLabel" (near-identical descriptions): keep one tool and remove or rename the other
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write
- R5 (info): description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases

### RestoreIssueLabel

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R4 (warning): same action as "RestoreInitiativeLabel" (near-identical descriptions): keep one tool and remove or rename the other
- R4 (warning): same action as "RestoreProjectLabel" (near-identical descriptions): keep one tool and remove or rename the other
- R5 (warning): description is thin (only 17 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### ListProjectLabels

- R5 (warning): description is thin (only 9 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call

### CreateProjectLabel

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 17 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### UpdateProjectLabel

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 12 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### DeleteProjectLabel

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 9 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### MergeProjectLabels

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### RetireProjectLabel

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R4 (warning): same action as "RetireInitiativeLabel" (near-identical descriptions): keep one tool and remove or rename the other
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write
- R5 (info): description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases

### RestoreProjectLabel

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R4 (warning): same action as "RestoreInitiativeLabel" (near-identical descriptions): keep one tool and remove or rename the other
- R5 (warning): description is thin (only 17 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### ListInitiativeLabels

- R5 (warning): description is thin (only 7 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call

### CreateInitiativeLabel

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 17 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### UpdateInitiativeLabel

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 12 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### DeleteInitiativeLabel

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 9 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### MergeInitiativeLabels

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### RetireInitiativeLabel

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write
- R5 (info): description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases

### RestoreInitiativeLabel

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 17 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### CreateUserSkill

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### UpdateUserSkill

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### DeleteUserSkill

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 18 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### ListEligibleTeamsForSkillSharing

- R5 (info): description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases

### ListUserSkills

- R5 (warning): description is thin (only 9 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call

### GetWorkspaceUsageCreditBalance

No findings.

### GetWorkspaceUsageSpend

No findings.

### ListWorkspaceUsageSessions

- R5 (info): description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases

### ListTeams

- R5 (warning): description is thin (only 19 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call

### ListTeamMembers

- R5 (warning): description is thin (only 14 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call

### CreateTeam

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write
- R5 (info): description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases

### UpdateTeam

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 10 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### AddTeamMember

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write
- R5 (info): description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases

### BulkAddTeamMember

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### UpdateTeamMemberRole

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### RemoveTeamMember

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write
- R5 (info): description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases

### SuggestIssueProperties

No findings.

### UpdateIssue

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 13 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### BulkUpdateIssue

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### UpdateAttachment

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 8 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### DeleteAttachment

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 19 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### DeleteIssue

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 3 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### RestoreIssue

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 8 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### CreateAttachmentFromUpload

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### QueryIssueActivity

No findings.

### CreateIssue

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### ListIssueTemplates

- R4 (warning): same action as "ListDocumentTemplates" (near-identical descriptions): keep one tool and remove or rename the other
- R4 (warning): same action as "ListProjectTemplates" (near-identical descriptions): keep one tool and remove or rename the other
- R5 (info): description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases

### CreateIssueTemplate

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write
- R5 (info): description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases

### UpdateIssueTemplate

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write
- R5 (info): description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases

### ListUsers

No findings.

### GetCurrentUser

No findings.

### SearchEntities

- R4 (warning): same action as "RetrieveEntities" (same verb and object in the name): keep one tool and remove or rename the other

### RetrieveEntities

No findings.

### DescribeEntityTypes

No findings.

### CheckTriageResponsibility

- R5 (warning): description is thin (only 16 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call

### SearchDocumentation

No findings.

### ViewImage

No findings.

### ExtractImages

- R5 (info): description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases

### ListCycles

- R5 (warning): description is thin (only 13 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call

### UpdateCycle

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 13 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### UpdatePullRequestReviewFinding

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 12 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### RerunPullRequestReview

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### ListDocumentTemplates

- R4 (warning): same action as "ListProjectTemplates" (near-identical descriptions): keep one tool and remove or rename the other
- R5 (info): description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases

### CreateDocumentTemplate

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 15 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### UpdateDocumentTemplate

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 18 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### DeleteDocumentTemplate

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 11 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### ListProjectTemplates

- R5 (info): description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases

### CreateProjectTemplate

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 16 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### UpdateProjectTemplate

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write
- R5 (info): description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases

### ListInboxNotifications

No findings.

### UpdateInboxNotification

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### SetReminder

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### SuggestProjectProperties

No findings.

### CreateProject

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 3 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### CreateProjectSlackChannel

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### UpdateProject

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 3 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### DeleteProject

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 3 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### RestoreProject

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 8 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### CreateProjectMilestone

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 4 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### UpdateProjectMilestone

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 4 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### DeleteProjectMilestone

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 8 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### QueryProjectActivity

No findings.

### ListProjects

- R6 (warning): parameter "filter" is a free-form object with no schema: replace it with a few typed parameters
- R5 (info): description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases

### AggregateProjects

- R6 (warning): parameter "filter" is a free-form object with no schema: replace it with a few typed parameters

### ListProjectViews

- R4 (warning): same action as "ListIssueViews" (near-identical descriptions): keep one tool and remove or rename the other

### CreateProjectView

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 11 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R6 (warning): parameter "filter" is a free-form object with no schema: replace it with a few typed parameters
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### UpdateProjectView

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 18 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R6 (warning): parameter "filter" is a free-form object with no schema: replace it with a few typed parameters
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### DeleteProjectView

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 5 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### ListProjectUpdates

No findings.

### CreateProjectUpdate

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### GetProjectUpdateDraft

- R5 (warning): description is thin (only 11 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call

### UpsertProjectUpdateDraft

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 18 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### DeleteProjectUpdateDraft

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 7 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### UpdateProjectUpdate

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### DeleteProjectUpdate

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 5 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### ListReviewCriteria

No findings.

### SaveReviewCriterion

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### DeleteReviewCriterion

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### GetRiskAssessment

- R5 (info): description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases

### UpdateRiskAssessment

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### ListAutomations

No findings.

### CreateAutomation

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R6 (warning): parameter "conditionPrompt" is a free-form object with no schema: replace it with a few typed parameters
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write
- R5 (info): description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases

### ListAutomationRepositories

- R5 (warning): description is thin (only 17 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call

### UpdateAutomation

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write
- R5 (info): description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases

### EditAutomation

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R6 (warning): parameter "conditionPrompt" is a free-form object with no schema: replace it with a few typed parameters
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### DeleteAutomation

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 3 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### RunAutomation

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write
- R5 (info): description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases

### PostComment

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### EditComment

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 3 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### DeleteComment

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 3 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### ResolveComment

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 19 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### ListDocuments

No findings.

### SuggestDocumentProperties

No findings.

### CreateDocument

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 3 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### UpdateDocument

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 3 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### DeleteDocument

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 4 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### RestoreDocument

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 8 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### ShareDocument

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### PinDocument

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write
- R5 (info): description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases

### ListTeamResources

No findings.

### CreateTeamResource

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write
- R5 (info): description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases

### UpdateTeamResource

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write
- R5 (info): description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases

### DeleteTeamResource

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write
- R5 (info): description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases

### ListWorkspaceResources

No findings.

### CreateWorkspaceResource

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 16 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### UpdateWorkspaceResource

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write
- R5 (info): description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases

### DeleteWorkspaceResource

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write
- R5 (info): description has no "when to use" language (use, when, for, instead, before, after, only): say when to reach for the tool and what to use instead in near cases

### ListIssues

- R6 (warning): parameter "filter" is a free-form object with no schema: replace it with a few typed parameters

### ListIssueViews

No findings.

### CreateIssueView

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 12 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R6 (warning): parameter "filter" is a free-form object with no schema: replace it with a few typed parameters
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### UpdateIssueView

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 6 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R6 (warning): parameter "filter" is a free-form object with no schema: replace it with a few typed parameters
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### DeleteIssueView

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R5 (warning): description is thin (only 5 of the 20 words wanted; nothing saying when to use it): say what the tool does, when to use it, what to use instead in near cases, and add one example call
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### SuggestIconProperties

- R5 (warning): description is thin (only 19 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call

### ReadFile

No findings.

### PrepareFileUpload

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### CreateFile

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### SubmitToolFeedback

- R9 (critical): looks like a write ("destructiveHint" in its annotations) with no confirmation: add a confirmation token parameter or a sibling propose/confirm tool, so it runs only after a person approves
- R11 (warning): looks like a write ("destructiveHint" in its annotations) with no idempotency key: add an idempotency key parameter, so a retried call does not repeat the write

### ReadSkillGuide

- R5 (warning): description is thin (only 19 of the 20 words wanted): say what the tool does, when to use it, what to use instead in near cases, and add one example call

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
