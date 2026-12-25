# Playbooks

A playbook is a Markdown file that tells an agent how to do one job with a server's tools. `vetlayer playbook test` checks one against the server's tool list and, if you have recordings, against what agents did. It is a hidden command and may change. It never calls a tool.

## The file

```
---
name: triage-a-ticket
description: Look at the open tickets, read one, and find out who raised it.
tools:
  - get_tickets
  - get_ticket_by_id
  - get_customer_by_id
---

Call `get_tickets` ...
```

The file starts with a line `---`, YAML, and a closing line `---`; the Markdown follows. The only keys are `name` and `description` (strings, both optional) and `tools` (a non-empty list of tool names, in the order the playbook uses them). The YAML is read with `yaml.safe_load`. A file over 256 KiB, one that is not UTF-8, one that does not start with `---` (a byte order mark counts), a key other than those three, or a `tools` that is not a list of non-empty strings is refused with a fixed sentence and exit code 2. The sentence never repeats anything from the file or its path.

`examples/bikeshop/playbooks/triage-a-ticket.md` is a playbook for the invented bike-shop server.

## The command

```
vetlayer playbook test FILE (--file PATH | --stdio COMMAND | --url URL [--header 'NAME: VALUE']) [--dir PATH] [--json] [--fail-on warning] [--timeout SECONDS]
```

The tool list is read as `vetlayer lint` reads it, and the playbook file is read first: a refused file stops the command before any server is started or contacted.

Checks, all reported as rule R13 (a playbook ships only if the plain-text version works):

- Every entry of `tools` is the exact name of a tool on the server. One that is not is critical.
- The text names no server tool outside `tools`. A tool counts as named when its exact name is the whole content of an inline code span, outside fenced code blocks. One that is not listed is a warning.
- With `--dir`, how many recorded sessions called the listed tools in the listed order, other calls allowed between, out of how many. The directory is the one `vetlayer proxy` records into; the index is rebuilt when it is stale, as `vetlayer report` does. No session following the playbook is not a failure.

Exit code 1 when a finding is critical (with `--fail-on warning`, also a warning), 2 when the file, the server or the recording directory cannot be used, otherwise 0. `--json` prints one object: `playbook` (`name`, `tools_listed`, `tools_found`), `findings`, and `sessions` (`following`, `total`), which is null without `--dir`.
