# Playbooks

`vetlayer playbook test` is not released yet and may change.

A playbook is a Markdown file that tells an agent how to do one job with a server's tools. `vetlayer playbook test` checks one against the server's tool list and, if you have recordings, against what agents did. It is a hidden command. It never calls a tool.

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

The file starts with a line `---`, YAML, and a closing line `---`; the Markdown follows. The only keys are `name` and `description` (strings, both optional) and `tools` (a non-empty list of tool names, in the order the playbook uses them). The YAML is read with `yaml.safe_load`, so a key given twice takes its last value and YAML merge keys (`<<`) are read.

## What is refused

Each refusal is one fixed sentence on stderr and exit code 2. The sentence never repeats anything from the file or its path, and no server is started or contacted first.

- The path is not a regular file that can be read (it is missing, a directory, a pipe, or unreadable). A symlink to a regular file is followed.
- The file is larger than 256 KiB.
- The file is not UTF-8 text.
- The file does not start with a line `---` (a byte order mark counts), or has no closing line `---`.
- The front matter is not YAML, or is not a mapping.
- A key other than `name`, `description` and `tools`.
- `tools` is missing, is not a list, is empty, or has an entry that is not a non-empty string.
- `name` or `description` is present and not a string.

## What the output repeats

A `name` and a tool entry that the server lacks come from the file, so they are printed only when they are 1 to 64 characters of letters, digits, `_`, `.` and `-`. The name otherwise prints as `playbook` (null in `--json`), and an entry is named by its position in `tools`.

`examples/bikeshop/playbooks/triage-a-ticket.md` is a playbook for the invented bike-shop server.

## The command

```
vetlayer playbook test FILE (--file PATH | --stdio COMMAND | --url URL [--header 'NAME: VALUE']) [--dir PATH] [--json] [--fail-on warning] [--timeout SECONDS]
```

The tool list is read as `vetlayer lint` reads it, and the playbook file is read first: a refused file stops the command before any server is started or contacted.

Checks, all reported as rule R13 (a playbook ships only if the plain-text version works):

- Every entry of `tools` is the exact name of a tool on the server. One that is not is critical.
- The text names no server tool outside `tools`. A tool counts as named when its exact name is the whole content of an inline code span, outside fenced code blocks. One that is not listed is a warning. Inline spans follow CommonMark's rule, and all spaces at both ends of a span are dropped. Block structure is simplified: only fenced blocks are skipped, so an indented code block is not skipped, and a span is not cut at a heading, a quote or a list item. A warning can therefore be missed or be extra in such text.
- With `--dir`, how many recorded sessions called the listed tools in the listed order, other calls allowed between, out of how many. A call that the proxy's guard held or refused did not reach the server and does not count; the call that confirms a held one does. An entry that the recorder could not have listed (such as `<unlisted>`) is never followed by any session. The directory is the one `vetlayer proxy` records into; the index is rebuilt when it is stale, as `vetlayer report` does. No session following the playbook is not a failure, but a directory with no recorded session is refused: give the directory that has the `sessions` folder in it, and check that its files can be read.

Exit code 1 when a finding is critical (with `--fail-on warning`, also a warning), 2 when the file, the server or the recording directory cannot be used or the recording directory has no recorded session, otherwise 0. `--json` prints one object: `playbook` (`name`, `tools_listed` (distinct entries), `tools_found`), `findings`, and `sessions` (`following`, `total`), which is null without `--dir`.
