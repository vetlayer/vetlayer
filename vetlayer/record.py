"""The session recorder: one JSONL file per proxied MCP session.

The file may later leave the machine, so the recorder writes nothing a client or server chose
unless a door below keeps it. Every string a client or a server chose is "outside text". The
rule: outside text reaches the file only through one of these doors; everything else is
replaced by a marker that carries only a type and a size (`<redacted:N>` for a string of N
characters, `<redacted:number>`, `<redacted:bool>`, `<redacted:null>`, `<redacted:object:N>`,
`<redacted:array:N>`, `<redacted:key>` for a count of keys, `<redacted:other>` for a value that
is not JSON).

The doors:

1. `method`: kept only when it is a method name of the pinned `mcp` SDK, else `"other"`.
2. `id`: an integer with 0 <= id < 2**31 (an exact `int`, never a bool) is written as it is; any
   other id is written `"#k"`, k counting the distinct such ids of the session in order of first
   appearance, and `"#?"` once 100,000 have been numbered (not for the requests of an exchange).
   The written id is only what is written; pairing reads the raw id. In a recording with
   exchanges some requests of a client and their answers have a `"#k"` of their own instead (see
   "Exchanges").

   Pairing. A message is plain or it is not. Only plain messages are tracked and paired. A
   message that is not plain is written as an `other` event that carries nothing from it
   (only `from`), is never paired with anything, and stops pairing for its sender: that side's
   requests get no paired response for the rest of the session. A response is read through a
   request's doors only while the requesting side's request stream has no such gap and exactly
   one request with that id is outstanding from that side. The doors decide what a value is by
   its exact type (`type(x) is str`, never a subclass).

   Plain, at the parse level (`parse_message`, which is given the raw line): strict UTF-8
   without a byte order mark; strict JSON with nothing after the value; no repeated key at any
   depth (after escapes are decoded); no lone surrogate escape; no CR or LF anywhere but at the
   end of the line (between two tokens of a body of the HTTP proxy, which is one message
   whatever its line breaks, they are allowed: `line=False`); no `NaN`, `Infinity` or number
   that overflows; nesting within the parser's bound. Any other line is `AMBIGUOUS`, because a
   lenient reader somewhere may take a message out of it. A line that is empty or only JSON
   whitespace is `BLANK` and is ignored entirely.

   Plain, at the top level: an exact `dict`, or a non-empty `list` of at most MAX_BATCH items
   that are each such a dict. Any other value is not plain, a scalar that parsed as JSON
   included. In a batch each item is judged on its own: an item that is not a dict has cause
   `batch`; items past MAX_BATCH are not recorded, counted in `dropped`, and have cause
   `batch`.

   Plain, by keys: every top-level key is exactly one of `jsonrpc`, `id`, `method`, `params`,
   `result`, `error`. There is no list of variants: any other key (a case variant, a control
   character, a look-alike letter, a trailing space) makes the message not plain.

   Plain, by shape: `jsonrpc` is exactly the `str` `"2.0"`, and the message is exactly one of
   a request (`method` a `str`, `id` canonical for the side, no `result`, no `error`), a
   notification (`method` a `str`, no `id` key at all, no `result`, no `error`) and a response
   (no `method`, an `id` key, exactly one of `result` and `error`). A canonical id is an exact
   `int` with 0 <= id < 2**31, or an exact `str` of 1 to 128 characters all in U+0020..U+007E
   with no space at either end;
   nothing else, not even `1.0`. A side's first tracked request fixes its id kind (int or
   str); a request of the other kind is not canonical for it. A response whose id is not
   canonical is plain and pairs with nothing. A request beyond MAX_PENDING outstanding ids is
   plain, is written, and is not tracked: it stops pairing with cause `limit`.

   Plain, by nested keys: a client's `tools/call` request has an exact `dict` for `params` (when
   it has `params`), and no key in `params` that is not `name`, `arguments` or `_meta` but looks
   like one of them; likewise a client's `initialize` request against `protocolVersion`,
   `clientInfo` and `capabilities`, and its `clientInfo` against `name` and `version`. Other
   unknown keys are ignored, so newer protocol fields cost nothing. "Looks like" has one
   definition, `fold`: NFKC, then upper-casing and case folding, then removal of every character
   that is not a letter, a digit or an underscore; two keys look alike when their folds are equal.
   A key of more than MAX_FOLDED (256) characters is not folded and looks like every key it is
   compared with, here and in every rule below. How slow a long one is to fold depends on the
   Python version, down to the patch release: it was with 3.12.13, 3.13.3 and 3.14.5, and was
   not with 3.14.6. For all of one message, with every item of a batch, at most MAX_FOLDED_KEYS
   (65,536) characters of keys are folded; a key is counted once however often it is in the
   message, and one the recorder reads (such as `name`) is not. From the first key that does not
   fit, each that was not folded looks like every key it is compared with. So a mapping that has
   such a key has a look-alike, and one with only keys the recorder reads, or that were folded
   before, is read as always. The `params` (and `clientInfo`) of all requests of a client's
   batch come first, then the other mappings in the order in which they are read.

   A paired response whose `result` has a key that looks like one that chooses how it is read
   (`tools` in a `tools/list` result; `serverInfo` with its `name` and `version`,
   `protocolVersion` and `capabilities` in an `initialize` result; `structuredContent`, `content`
   and `isError` in a `tools/call` result) is written as an unpaired response with
   `"unpaired": "ambiguous"` and nothing is registered from it; it does not stop pairing.

   Two requests outstanding on one id make it ambiguous until both are answered. The pending
   key is the pair of the side and the raw canonical id. After a gap a side's requests are
   still written through their own doors, and the other side is unaffected. A response that is
   not paired is written with no method, tool, identity or allowlisted value, no `tools` event
   and no registration; it keeps `ok`, `bytes` and a bounded `error.code`, and an `unpaired`
   field: `"gap"` (the requester's stream has a gap), `"ambiguous"` (two requests were
   outstanding on the id, or the result has a look-alike key) or `"unknown"` (no request, or a
   non-canonical id).

   The caller that reads lines owes the recorder every one: `parse_message` then `message`
   for a line it has, `lost` for anything it could not hand over whole (a line over its cap,
   chunks dropped from a queue). A caller that skips a line without calling `lost` breaks the
   pairing rule. The causes written in `pairing_stopped` are `parse` (`AMBIGUOUS`), `keys`,
   `shape`, `id`, `kind`, `limit`, `batch`, `lookalike` and `lost`.

   Exchanges. Over HTTP a server answers a request on the connection it came on, so the caller
   gives each message the number of the exchange it was in (`exchange=`), and says when nothing
   more comes in it (`finish`). A client's requests are then remembered for each exchange alone: a
   response of the server is paired only with a request of its own exchange, and is `unknown` when
   there is none, as on a stream that no request opened. So is all that stops the pairing of a
   client's requests, and the kind of its ids: a message that is not plain is an `other` event as
   ever, and stops its own exchange only. `pairing_stopped` for `client` is then null; the `other`
   events and `lost` tell what was not read. What MAX_PENDING bounds is counted for all exchanges
   together, apart from the requests of the server, but each exchange has room for one request
   whatever the others have. A client answers a request of the server in another exchange, so
   those are paired, and stopped, in the whole recording.

   A reader of the file pairs by the written id. So that this is right too, a request of an
   exchange is written with a `"#k"` that nothing else has, and its answer with the same, when
   its id as door 2 writes it was already given to a request that has no answer yet or whose
   exchange ended without one, or when door 2 has no number left for it. At most MAX_UNANSWERED
   written ids are remembered for that; past them every request gets a `"#k"` of its own.
3. `tool`: kept only when the name is exactly one that a `tools/list` result of this session
   listed. A name passes the tool-list door only when it is clean: printable ASCII
   (U+0021..U+007E, with single spaces between such characters), at most 200 characters, no
   `<` or `>`, and `one_line` leaves it unchanged. A clean name is written exactly as listed.
   A tool entry that is not registered (an unclean name, a name that is not a string, an entry
   that is not a valid tool, an entry beyond the first 2000) is counted in the `tools` event's
   `unclean` field and never written by name; its calls are `"<unlisted>"` (a guarded tool
   excepted, see below). Properties with an unclean name are counted per tool in
   `params_unclean`. The registry holds at most 2000 tools: a tool listed after that is written
   in its `tools` event but is not registered, so its calls are `"<unlisted>"` (a guarded tool
   excepted). The `tools` event writes each tool's read/write class and its declared top-level
   property names, never descriptions; when it would not fit one line it gives up
   `params_unclean`, then the property lists, then the names (a size marker), and the tools stay
   registered.

   One exception, for the names of the guard (see "The guard"): a call whose name is exactly one
   of the clean names that a `guard` event of this session was written with, whole, is written
   with that name when no tool list of the session registered it. A look-alike is not that name.
   The tool does not become known by it: such a call has no `class`, no declared keys and no
   allowlist entry of its tool, and its arguments follow the rules for an unlisted tool. Its
   answer, and the error facts of it, carry the name the call was written with. Without a
   `token_param` there are no such names.
4. Argument keys: a top-level key of a tool call's arguments is kept only when its exact
   characters are those of a clean property name the tool declared; it is written as declared.
   The other keys are counted under `<redacted:key>`.
   A `tools/call` request whose tool is registered also writes `class`: the class of the
   listing the registry currently holds for that name (`"read"`, `"write"` or null), so the
   latest `tools/list` that names the tool wins and a tool that leaves a later list keeps the
   class it last had. The value comes only from that fixed set; an unlisted call has no `class`.
5. Argument values, structured result values and the error message: markers, unless their
   path is on the `Allowlist`. An allowlisted path keeps a scalar found exactly there: a string
   of at most 256 characters, an integer within +-(2**53 - 1), a finite float, a boolean or
   null; a string that starts with `<redacted` or is `<unlisted>` is not kept, so a marker is
   always a marker. Objects are entered only along allowlisted paths (their other keys are
   counted, not written); an array is entered only on the way to a deeper allowlisted key,
   and a scalar that is an array element is never kept; an event is looked into at most 8
   levels deep and 200 nodes wide. `error.data` and the rest of a message have no door.
6. Identity and protocol: client name, client version, server name and server version are
   written when they have at most 64 characters of `[A-Za-z0-9 ._/+()-]` starting with a
   letter or digit, else as a marker. Each can therefore carry up to 64 characters of that
   alphabet chosen by the peer. In a session with the guard on, one that holds something in the
   shape of a confirmation token is a marker too (see "The token parameter"). A protocol
   version is written when it is `YYYY-MM-DD` or a dotted number of at most three parts of at
   most four digits, else `"other"`. Capability names are written only from the SDK's fixed
   set.

   Each side's identity is written once per session, on the event of the first message that
   carries it, in the fields `client` and `protocol` of a request event and `server` of a
   response event (`protocol` there only with an `initialize` answer). A message carries it
   in one of two places.

   `initialize`. The client's `initialize` request carries it in `params.clientInfo` and
   `params.protocolVersion`. When the request is plain and the client's identity is still
   open, its event writes `client` and `protocol`, with markers for what is missing (a
   `clientInfo` that is not an exact `dict` writes two `<redacted:null>` markers), and the
   client's identity is then written; otherwise the event writes neither. A key of `params`
   or of `clientInfo` that looks like one the recorder reads without being it makes the
   request not plain: the line is written as an event of kind `other` that carries no
   identity, it stops the client's pairing (cause `lookalike`), and it leaves the client's
   identity open. The server's answer to it
   carries the identity in `result.serverInfo` and `result.protocolVersion`, but only when
   `result` is an exact `dict`: an answer that is an error, or whose `result` is anything
   else, writes no `server` and no `protocol` and leaves the server's identity open.

   `_meta`. Any other plain request of the client carries it in `params._meta`, under
   `io.modelcontextprotocol/clientInfo` and `io.modelcontextprotocol/protocolVersion`, and any
   other paired, plain response of the server in `result._meta`, under
   `io.modelcontextprotocol/serverInfo`; a client that opens with `server/discover` and a
   server that answers it say who they are this way, on every message. Nothing else of
   `_meta` is read or counted: not the capabilities, not any other key. The `_meta` of an
   `initialize` message is not read. An unpaired response never gives identity and does not
   close it.

   Once a side's identity is written, no later message changes or repeats it. A `_meta` carrier is
   ambiguous, and nothing is read from it, when `params` (or `result`) has a key that is not
   `_meta` but looks like it; when `_meta` is not an exact `dict`; when `_meta` has a key that is
   not exactly an identity key but looks like one; or when the info under it is not an exact
   `dict` or has a key that looks like `name` or `version` without being it. A key of more than
   MAX_FOLDED characters in any of the three looks like all of these, and so does one past
   MAX_FOLDED_KEYS characters of keys in the message. Ambiguity closes that side's identity for
   the session, so it is recorded as absent and a later message cannot supply a different one. It
   does not stop pairing: identity is not used to pair a response or to read a tool call. A
   `_meta` with none of the identity keys and no look-alike of one is not a carrier, and a later
   message can be. A message that is not plain, a notification and a request of the server are
   never carriers.

7. Content block types: kept only from a fixed set; the length of the block is a number.
   `error.code`: an integer within +-100000 is kept; anything else is the marker of its type.
8. `args_hash`: the first 16 hex characters of an HMAC-SHA256 over the canonical JSON of the
   full arguments (sorted keys, compact, ASCII; less the token parameter when the recorder has
   one, see "The token parameter"), keyed with the local salt. The salt is never
   written to a session file. An existing salt file is used only under the rule of `load_salt`
   (the user's own private 32-byte regular file), which also says what that rule does not stop.
9. The text of an error: four facts and no character of it. The event of a paired response to a
   `tools/call` that is not ok, when the server wrote it, holds in `error`, in this order, `words`,
   how many words the text has (split at white space), `names_tool`, whether it names a tool of
   this session other than the called one, `names_param`, whether it names a parameter that the
   called tool declared, and `names_called_tool`, whether it names the tool that the call asked for
   by name, listed or not. A number, true, false and null are all that is written there: no name
   that was found and no position. They stand beside `code` and `message`, whatever the allowlist
   holds, and leave with the rest of `error` when the event does not fit one line. What goes wrong
   while a text is read leaves the four keys out and costs nothing else.

   The text is `error.message` when that is a string, or, for a result with `isError`, the `text`
   of its content blocks of type `text`, each on its own: no word and no name spans two blocks. No
   text has 0 words and names nothing; a `message`, a `content` or a `text` of a block that is
   missing or null adds no text. An `error` that is not an object, a `content` that is not a list,
   one of the blocks read that is not an object, or a `message` or a `text` of one of the blocks
   read that is neither a string nor null, may hold text that is not read: all four are null.
   `structuredContent`, `error.data` and other blocks are not read.

   A name is there when its exact characters stand in the text and are not part of a longer run of
   letters, digits and underscores. So `get_bike` is in "Call get_bike." and not in `get_bikes`,
   and a name counts beside any other sign: `get-bike` is in `get-bike-parts`, and `bike` is in
   both. A parameter that has an ordinary word for a name, such as `id` or `name`, counts whenever
   that word is there.

   The called tool's own name stops counting for `names_tool` where it stands: a name of another
   tool counts only at a place that does not lie inside a place where the called name stands as a
   whole. So for a call of `get-bike-parts`, "Error executing tool get-bike-parts" names no other
   tool even when `get-bike` is listed, and "get-bike-parts failed; call get-bike first" does; for
   a call of `get-bike`, "get-bike-parts" names both the called tool and another one. `words`
   counts the text as it is.

   At most the first MAX_ERROR_TEXT (4096) characters of the text are read, of all blocks together,
   and the first MAX_CONTENT_BLOCKS (20) blocks. The text is never folded or normalized, and the
   names are looked up by what stands in the text, not searched for one by one: each fact tries at
   most MAX_LOOKUPS (16384) names at places of the text, so the time has a bound however long the
   text and the tool list are. The places of the called name are found with the tries of
   `names_called_tool`, those of other tools with the tries of `names_tool`. A name found before
   that stands; a fact that runs out of tries before it finds one is null.

   What is not known is null, never false. `names_tool` is null when no tool is registered,
   `names_param` when the called tool is not, and `names_called_tool` when the name the call asked
   for is not clean (door 3). Each is null when no name was found and the text goes on after the
   part read, or a name was left out: a tool that is not registered, or a property that is unclean
   or beyond the first 50 (door 3). `names_tool` is null too when another tool was found but the
   places of the called name are not known, or when, in a block or message that goes on past the
   part read, the first one found starts later than the length of the called name before the cut: a
   place of the called name that the cut hides may hold it. `words` counts the part read, and is
   null when the text goes on and that part has fewer than MIN_CUT_WORDS (15) words: so few words
   in the part read say little of how many the whole text has.

The closing `session_end` event carries `reason` (`close`, `timeout` or `error`), `requests` and
`responses` (counts of plain requests and responses seen), `dropped` (events not written because
the file was full, there was no room or a write failed, items past MAX_BATCH, notes and `lost`
calls that were refused, and messages that could not be recorded), `lost` (per side, how many
times `lost` was called) and `pairing_stopped`. For each of `client` and `server`,
`pairing_stopped` is `null` while pairing runs, or `{"seq": N, "cause": C}` once it stopped: N is
the `seq` of the last line written before the gap, and C is one of the causes above. Only integers
and these fixed strings are written there. In a session recorded with the guard on, the proxy
can also give the number of `tools/call` lines its guard passed on, an unguarded call forwarded
or a confirmed call rewritten, and the event then ends with `guard_passed_on`, that integer; over
HTTP it is the number of those that belong to this recording (see `proxy/http_trail.py`). It
is written only in such a session and only when it is exactly an int from 0 to
MAX_GUARD_PASSED_ON; any other value given is not written and is counted in `dropped`. A
recording made with the guard off never has it.

A `note` event (`Recorder.note`) is written by the proxy for something it did itself; its
`what` is one of the fixed strings in `NOTES`, so it carries nothing from either peer and has
no door. The HTTP proxy writes `recording_stopped` before it closes a recording because nothing
more can be recorded, and `recording_started_again` in one that it opens after that, with two more
fields: `stopped`, the time at which it stopped, in the form of `t`, and `missed`, an integer: how
many requests, of all callers, were not recorded meanwhile.

The guard. When the proxy runs with its guard on, it tells the recorder what the guard decided
about a client's line: `Recorder.message(..., guard=, cause=)`. The event that the message produces
then carries `guard`, one of `GUARD_WORDS` (`held`, `confirmed`, `refused`), and, when it is
`refused`, `cause`, one of `GUARD_CAUSES` (the guard's own fixed causes, and `declined`,
`unknown_caller` and `not_recorded`, which only the HTTP proxy writes). The two fields stand last in
the event, `guard` before `cause`, on whatever event the message produces: the `request` event of a
call or of another request; the `notification` or `response` event of a notification or an answer
the guard refused for a key that changes objects (`unsafe_key`), and the `notification` event of a
`tools/call` without an id, which it refuses for that (`call_id`); or the `other` event of a line
that is not plain, which is the event of every single line the guard refused for its form
(`not_a_message`), for its `jsonrpc` (`jsonrpc_version`) or for the id of a `tools/call` that has an
`id` (`call_id`), none of them plain, of every call of a guarded tool it refused for an id that is a
str or an int pairing does not accept (`call_id_range`), which is not plain either, and of every
single line it refused for a key at its top that does not belong to its kind of message
(`extra_key`), but for one: an answer whose extra key is `params` is plain when the rest of it is,
since the recorder reads the six keys and not the kinds, and its event is then a `response` event
that carries the cause. The guard decides a line as a whole, and a batch is one line with several
events. In a batch that holds `tools/call` requests, the event of each of them carries the two
fields and no other event of the batch does, so no `request` event of a call in a refused batch
reads as one that was let through; in a batch without one (a `tools/call` without an id is a
notification), the first event of the batch carries them and no other, whatever its kind: a batch
refused for its form, for its `jsonrpc`, for a key that changes objects or for an extra key can have
a `request`, a `notification`, a `response` or an `other` event first. A line is therefore in the
file with the guard's word once for each call it holds, or once. Both are fixed words chosen by the
proxy, so they carry nothing from either peer and have no door. The HTTP proxy tells the recorder
the same things, so that a report does not care which proxy made the file; it writes `declined`,
`unknown_caller` and `not_recorded` too, for sentences of its own that the guard does not have. They
are written only for a message of the client; a word or a cause outside the sets, a cause beside a
word that is not `refused`, and either of them on a message that is not the client's are not
written, the event is written without them, and the message is counted once in `dropped`.

The sender `proxy` is for a response the proxy wrote to the client in the server's place: its
answer to a call the guard holds, or to a call or another request it refuses. It is paired
against the client's requests and read through the same doors as a server's response, with the
same `unpaired` words, and its event has `from` `proxy`. Only the client's request stream
decides whether it is paired; a gap in the server's does not. It never gives identity, never
registers a tool and never writes a `tools` event. A message of the proxy that is not a plain
response is written as an `other` event with `from` `proxy` and stops nobody's pairing. The text
of such an answer, the proposal and the token in it, has no door: the event holds the types and
lengths of its content blocks and nothing else of it, and the allowlist does not apply to it, so
a value of its `structuredContent` or of an error object is a marker whatever the allowlist
names.

The token parameter. A recorder that is given `token_param`, the name of the argument a confirming
call carries its token in, applies one more rule to every `tools/call` of the client, whatever the
tool: a top-level key of the arguments that is the token parameter or looks like it (`fold`, and any
key of more than MAX_FOLDED characters, as the guard has it, or past MAX_FOLDED_KEYS characters of
keys in the message) is never written as a key. It is counted under `<redacted:key>` even when the
tool declared it, so its value is never looked into and nothing under it passes the allowlist,
whatever that holds. `args_hash` is computed over the arguments without those keys, so it does not
come from the value of the token parameter, and a call and the call that confirms it have the same
hash.

The value of the token parameter of a call is therefore never written from its arguments. A
token that a client puts anywhere else goes through the doors as any other text: in another
argument it is written when the allowlist has an entry for that path, and so is one that a
server repeats in a result or an error message. Some text needs no such entry. The names of the
tools a server lists and of their properties are written when they are clean (doors 3 and 4),
whatever they hold, so a token that a server repeats there is written. For a client's and a
server's name and version there is one more rule: with `token_param`, a value that holds 43 or
more characters of `A-Z`, `a-z`, `0-9`, `-` and `_` in a row (`TOKEN_SHAPE`, which every token
of the guard has) is written as a marker. That stops an unbroken token in one value and no more:
a client that splits its token between the name and the version, or writes it in another form,
such as with a space inside, has the pieces written. They are worth little: only the guard of the
session that gave the token takes it, for the one call it was given for, once and before it
expires. Without `token_param` there are no such rules.

`session_start` carries `"guard": true` when the recorder was given a `token_param`, which the
proxy gives exactly when its guard is on, and has no `guard` key otherwise. In a session that
has it, a client's `tools/call` request without a `guard` field is one the guard looked at and
let through.

A `guard` event (its `kind` is `guard`) holds the names of the tools the guard holds calls to, as
the list `tools`: the recorder is given them as `guarded_tools` and writes them right after
`session_start`, in name order, in as many events as the line limit asks for. They are the
user's own words, from the config, which bounds and checks them, so they have no door; a name
there need not be one that a tool list of the session names. No names give no event, and
neither do names without a `token_param`. Nothing else of the guard's config is written.

A name there is also the one name that door 3 writes on a call that no tool list of the session
names (a recording that starts in the middle of a client's work, over HTTP, holds such calls).
Only the names that a `guard` event was written with, whole and not shrunk to a marker, and
that are clean (as door 3 says), count; so a name that is in the config and not in the file is
never written on a call, and the file holds every name it writes this way.

Lost messages that the guard decided about. A message of the client that the guard held, confirmed
or refused, and that the proxy could not hand over whole, is not a message the report may forget:
a confirmed one ran. `Recorder.lost(side, guard=, cause=)` tells it, and `Recorder.message(...)`
tells it itself when it cannot write a message that has a word. Either writes one `other` event for
each such message, with `from` `client`, `reason` `lost`, the word and, beside `refused`, the cause,
and nothing of the message: no tool, name, id, hash, size or caller. A lost message without a word
is told as before, by one event for a side and then a count. The counts of `session_end.lost` count
each call of `lost`, whatever it says. These events have room of their own. A file with a
`token_param` keeps `LOST_RESERVE` bytes (a quarter of a small file at most) that only they may
use, so a message that filled the file cannot take their place; they are not asked of the `room`
the proxy gives, so a spent budget does not refuse them; and they are written after the file is
full, up to the end of the reserve. What does not fit the reserve, or a file that failed, is not
written and is counted: `session_end` has `guard_unwritten`, how many, and a recording that has it
says that its counts of guarded calls are not complete. A proxy that has words that no recording
could take tells it with `guard_incomplete`. A recording that ends without `session_end` cannot say
it. With no `token_param` none of this is written, and the files are as before.

What the report may say of a session with a `token_param` is in `session_end.guard_unsaid`,
always written: how many messages of the client are in no file and have no word there, for
whatever reason (told by `lost` without a word, a full file, a failed write, no room in the
budget, items of a batch over `MAX_BATCH`). A message whose word was told or counted in
`guard_unwritten` is not one of them, and neither is one that the caller said it would tell
again (`lose_word` False) and did; a batch that is cut and not told again is. A message of the
server is none of them. A session without a `token_param` has no such field.

`session_start` carries `"shared": true` when the recorder was made with `shared=True`, and has no
`shared` key otherwise. The HTTP proxy does that for a recording of requests that nothing tells
apart: they can be of several clients. Their messages have exchanges, so that no client's request
is paired with the answer to another's.

There is no door for headers, access tokens, environment variables or the upstream command line:
the event model has no field for them and the public API has no parameter that accepts them.
Descriptions of tools are never written.
"""

import bisect
import errno
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import stat
import time
import unicodedata
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, get_args

import mcp.types as mcp_types
from pydantic import BaseModel

from vetlayer import __version__
from vetlayer.rules.words import tool_class
from vetlayer.surface import Tool, one_line

__all__ = [
    "AMBIGUOUS",
    "BLANK",
    "GUARD_CAUSES",
    "GUARD_WORDS",
    "NOTES",
    "KNOWN_CAPABILITIES",
    "KNOWN_METHODS",
    "Allowlist",
    "Recorder",
    "SaltRefused",
    "fold",
    "id_kind",
    "is_plain_identity",
    "load_salt",
    "lookalike",
    "parse_message",
]

FORMAT_VERSION = 1
TRANSPORTS = ("stdio", "http")
MIN_SALT_BYTES = 16
SALT_BYTES = 32
MAX_TOOLS = 2000
MAX_PARAMS = 50
MAX_NAME = 200
MAX_CONTENT_BLOCKS = 20
MAX_ERROR_TEXT = 4096  # characters of an error's text that are read, of all its blocks together
MIN_CUT_WORDS = 15  # fewer words in the part read of a text that goes on are not written
MAX_LOOKUPS = 4 * MAX_ERROR_TEXT  # names tried in an error's text, for each of its three name facts
MAX_PENDING = 10_000
MAX_UNANSWERED = 10_000  # written ids of requests of an exchange that are not used again
_STARTED_AGAIN = "recording_started_again"  # the only note with fields of its own
NOTES = frozenset({"upstream_stdin_closed", "recording_stopped", _STARTED_AGAIN})
GUARD_WORDS = ("held", "confirmed", "refused")
# The causes of `vetlayer.guard.CAUSES`, which imports this module, and then the three that only the
# HTTP layer writes for its own sentences: `declined`, a person was asked and did not agree,
# `unknown_caller`, the layer could not tell who was asking or the server did not accept them, and
# `not_recorded`, the config wants a guarded call to be in a recording first, and it was not. A
# test holds all but those three equal to the guard's, in order.
GUARD_CAUSES = (
    "expired",
    "used",
    "unknown_token",
    "other_tool",
    "other_arguments",
    "lookalike",
    "unreadable",
    "not_a_message",
    "unsafe_key",
    "extra_key",
    "jsonrpc_version",
    "call_id",
    "call_id_range",
    "cap",
    "token_param_taken",
    "internal",
    "declined",
    "unknown_caller",
    "not_recorded",
)
MAX_ID_TEXT = 128
_MESSAGE_KEYS = frozenset({"jsonrpc", "id", "method", "params", "result", "error"})
MAX_ID_NUMBERS = 100_000
MAX_BATCH = 1000
MAX_NODES = 200
MAX_DEPTH = 8
MAX_KEPT_STRING = 256
MAX_IDENTITY = 64
MAX_FOLDED = 256  # a longer key is not folded, and looks like every key it is compared with
MAX_FOLDED_KEYS = 65_536  # characters of all keys of one message that are folded
MAX_LINE_BYTES = 64 * 1024
HEADER_ALLOWANCE = 512  # room for the common keys of a line
TAIL_RESERVE = 512  # room kept for the truncated event and the closing event
# With a guard, bytes of every file that only the lost events of guarded messages may use (the
# reserve is a quarter of a small file at most), and how many of those the proxies hold for a
# recording that cannot take them yet. Both are fixed, so what a client can make lost is bounded.
LOST_RESERVE = 4096
LOST_WORD_ROOM = 1024
_SHRINKABLE = ("args", "result", "tools", "params", "error")
SAFE_INTEGER = 2**53 - 1
MAX_ID = 2**31
MAX_ERROR_CODE = 100_000
MAX_GUARD_PASSED_ON = SAFE_INTEGER  # the largest count of calls a JSON number says exactly
UNLISTED = "<unlisted>"
KEY_MARKER = "<redacted:key>"
TOO_LARGE = "<redacted:too-large>"
CONTENT_TYPES = frozenset({"text", "image", "audio", "resource", "resource_link"})
_PRIVATE_DIRECTORY = 0o700
_PRIVATE_FILE = 0o600

_ARGS = "args"
_RESULT = "result"
_ERROR = "error"
_PATH_ROOTS = (_ARGS, _RESULT)
_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
# What a confirmation token of `vetlayer.guard` looks like; a test holds the two together.
TOKEN_SHAPE = re.compile(r"[A-Za-z0-9_-]{43}")
_IDENTITY = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._/+()-]*")
_PROTOCOL = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]{1,4}(?:\.[0-9]{1,4}){0,2}")
# A run of letters, digits and underscores, or one character that is neither that nor a space.
_WORD_OR_SIGN = re.compile(r"\w+|[^\w\s]")
_CLEAN_NAME = re.compile(r"[!-~]+(?: [!-~]+)*")
_SIDES = {"client": "server", "server": "client"}
# The events that carry a word of the guard.
_WORD_KINDS = ("request", "other", "notification", "response")
_PROXY = "proxy"  # the sender of a response the proxy wrote to the client in the server's place
_REASONS = ("close", "timeout", "error")


def _known_methods() -> frozenset[str]:
    """The `method` literal of every request and notification type in `mcp.types`."""
    names: set[str] = set()
    for type_name, candidate in vars(mcp_types).items():
        if not (type_name.endswith(("Request", "Notification")) and isinstance(candidate, type)):
            continue
        if not issubclass(candidate, BaseModel):
            continue
        field = candidate.model_fields.get("method")
        if field is None:
            continue
        names.update(arg for arg in get_args(field.annotation) if isinstance(arg, str))
    return frozenset(names)


def _known_capabilities() -> frozenset[str]:
    """The top-level capability names the SDK declares for clients and for servers."""
    names: set[str] = set()
    for model in (mcp_types.ClientCapabilities, mcp_types.ServerCapabilities):
        for name, declared in model.model_fields.items():
            names.add(declared.alias or name)
    return frozenset(names)


KNOWN_METHODS = _known_methods()
KNOWN_CAPABILITIES = _known_capabilities()


@dataclass(frozen=True)
class Allowlist:
    """Paths whose scalar values may be written: `(tool, ("args"|"result"|"error", key, ...))`.

    The tool is a tool name as listed in the session, or `"*"` for every tool.
    """

    entries: frozenset[tuple[str, tuple[str, ...]]] = frozenset()

    @classmethod
    def empty(cls) -> "Allowlist":
        return cls(frozenset())

    @classmethod
    def parse(cls, entries: Iterable[object]) -> "Allowlist":
        """Read entries of the form `<tool>:<dotted path>`, for example `*:args.status`.

        The entry is split on its LAST colon, so a tool name may contain dots and colons. The
        path must be `args.` or `result.` followed by keys, or exactly `error.message`; a key
        is never empty. A bad entry raises `ValueError` that names its position (from 0) and
        never repeats the entry.
        """
        parsed: set[tuple[str, tuple[str, ...]]] = set()
        for position, entry in enumerate(entries):
            parsed.add(_parse_entry(entry, position))
        return cls(frozenset(parsed))


def _parse_entry(entry: object, position: int) -> tuple[str, tuple[str, ...]]:
    refusal = ValueError(
        f"allowlist entry {position} is not of the form <tool>:args.<key>, "
        "<tool>:result.<key> or <tool>:error.message"
    )
    if type(entry) is not str:
        raise refusal
    tool, colon, dotted = entry.rpartition(":")
    if not colon or not tool:
        raise refusal
    path = tuple(dotted.split("."))
    if path == (_ERROR, "message"):
        return tool, path
    if len(path) < 2 or path[0] not in _PATH_ROOTS or not all(path[1:]):
        raise refusal
    return tool, path


class SaltRefused(ValueError):
    """An existing salt file was not used. The message is fixed text and names nothing."""


def load_salt(directory: Path) -> bytes:
    """The secret salt in `<directory>/salt`: 32 random bytes, made with mode 0600 on first use.

    A salt is made only when nothing has that name, and the name is given to it only when it is
    a finished file (`_make_salt`), so a process that is killed in between leaves no half-made
    `salt`. When another process puts one there first, that one is read and returned, so
    processes that start together in a new folder use the same salt. An `OSError` from making
    it, a file system without hard links included, reaches the caller: the salt is never
    written under its own name instead.

    An existing file is used only when it is a regular file (not a symlink, whatever it points
    to), owned by the user running this process, with no permission for group or others, and
    exactly `SALT_BYTES` long. It is opened without blocking and without following a symlink,
    and every check is made on the opened descriptor, never on the path a second time. At most
    one byte more than the expected length is read. Anything else, including a file that cannot
    be read, raises `SaltRefused`, so a bad salt is refused instead of repaired or replaced.
    The number of hard links to the file is not checked: a link is another name for a file that
    is already the user's own and private.

    This does not stop a folder that the same user unpacked from an archive, or copied: its
    salt is theirs by owner and mode, and it is known to whoever made the archive, who can then
    test guesses at a redacted argument against `args_hash` in that folder's recordings. The
    folder itself is not checked either; `_make_private_directory` sets mode 0700 only on a
    folder it creates and leaves an existing one as it is.
    """
    directory = Path(directory)
    _make_private_directory(directory)
    path = directory / "salt"
    try:
        os.lstat(path)
    except FileNotFoundError:
        made = _make_salt(path)
        if made is not None:
            return made
    return _read_salt(path)


def _make_salt(path: Path) -> bytes | None:
    """Put a new salt at `path` and return it, or return None when something has that name.

    The bytes are written and flushed to a file of mode 0600 with a random name in the same
    folder, `.salt-<32 hex digits>.tmp`, which is then linked to `path`: a link never replaces
    what is there. The temporary name is removed whatever happens, and a failure to remove it
    changes nothing else. One that a killed process left is not looked for: it is never read,
    and it is not removed because it can belong to a process that is making its salt now. After
    a kill between the link and the removal, or a failed removal, it is a second name of the
    salt in use, so it is as secret as `salt` itself.

    Without the flush a power loss soon after the link could leave an empty `salt`, which every
    later start refuses. The flush runs only when a folder gets its first salt. It has no time
    limit, and the proxy makes the salt after it starts the upstream and before it relays
    anything, so a stalled disk holds up the start of that session. A file system that refuses
    the flush gives an `OSError`, like any other step that fails.
    """
    salt = secrets.token_bytes(SALT_BYTES)
    temporary = path.with_name(f".salt-{secrets.token_hex(16)}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    descriptor = os.open(temporary, flags, _PRIVATE_FILE)
    try:
        try:
            _write_whole(descriptor, salt)
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        try:
            os.link(temporary, path)
        except FileExistsError:
            return None
    finally:
        try:
            os.unlink(temporary)
        except OSError:
            pass
    return salt


def _write_whole(descriptor: int, data: bytes) -> None:
    """Write every byte of `data`, going on after a short write; a write of nothing is an error."""
    while data:
        written = os.write(descriptor, data)
        if written <= 0:
            raise OSError("nothing was written")
        data = data[written:]


def _read_salt(path: Path) -> bytes:
    """The salt at `path` if it passes `_check_salt_status`, read at explicit offsets."""
    flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError:
        raise SaltRefused("the salt file cannot be opened") from None
    try:
        _check_salt_status(os.fstat(descriptor))
        salt = os.pread(descriptor, SALT_BYTES + 1, 0)
    except OSError:
        raise SaltRefused("the salt file cannot be read") from None
    finally:
        os.close(descriptor)
    if len(salt) != SALT_BYTES:
        raise SaltRefused("the salt file is not the right length")
    return salt


def _check_salt_status(status: os.stat_result) -> None:
    if not stat.S_ISREG(status.st_mode):
        raise SaltRefused("the salt is not a regular file")
    if status.st_uid != os.geteuid():
        raise SaltRefused("the salt file is not owned by the user")
    if status.st_mode & 0o077:
        raise SaltRefused("the salt file can be reached by group or others")
    if status.st_size != SALT_BYTES:
        raise SaltRefused("the salt file is not the right length")


def _make_private_directory(directory: Path) -> None:
    """Create `directory` (and missing parents) with the leaf at mode 0700 when it is new."""
    if directory.is_dir():
        return
    directory.parent.mkdir(parents=True, exist_ok=True)
    try:
        directory.mkdir(mode=_PRIVATE_DIRECTORY)
    except FileExistsError:
        pass


def _marker(value: object) -> str:
    """The text that stands for `value`: its type, and its size when it has one."""
    if type(value) is str:
        return f"<redacted:{len(value)}>"
    if type(value) is bool:
        return "<redacted:bool>"
    if type(value) in (int, float):
        return "<redacted:number>"
    if value is None:
        return "<redacted:null>"
    if type(value) is dict:
        return f"<redacted:object:{len(value)}>"
    if type(value) is list:
        return f"<redacted:array:{len(value)}>"
    return "<redacted:other>"


@dataclass(frozen=True)
class _View:
    """The allowlisted paths that apply to one tool, and every proper prefix of them."""

    exact: frozenset[tuple[str, ...]]
    prefixes: frozenset[tuple[str, ...]]
    reach: frozenset[tuple[str, ...]]


def _view_of(entries: frozenset[tuple[str, tuple[str, ...]]], tool: str | None) -> _View:
    exact = frozenset(path for name, path in entries if name == "*" or name == tool)
    prefixes = frozenset(path[:size] for path in exact for size in range(1, len(path)))
    return _View(exact, prefixes, exact | prefixes)


class _Walk:
    """Redacts the values of one event: at most MAX_NODES nodes, at most MAX_DEPTH deep.

    A node is visited once; a node that would pass either limit becomes its marker without
    being looked into. Objects are entered only along allowlisted paths and arrays are
    transparent on the way to a deeper allowlisted key, so an array element has the path of the
    array; a scalar that is an array element is never kept. Recursion is bounded by
    MAX_DEPTH.
    """

    def __init__(self, view: _View) -> None:
        self._view = view
        self._nodes = 0

    def arguments(self, value: object, declared: frozenset[str]) -> object:
        """The arguments of a tool call: only declared top-level keys are written.

        A key counts as declared when its exact characters are those of a clean property name
        the tool listed (see `_is_clean`).
        """
        self._nodes += 1
        if type(value) is not dict:
            return _marker(value)
        written: dict[str, object] = {}
        counted = 0
        for key, item in value.items():
            if type(key) is str and len(key) <= MAX_NAME and key in declared:
                written[key] = self.value(item, (_ARGS, key), 1)
            else:
                counted += 1
        if counted:
            written[KEY_MARKER] = counted
        return written

    def value(
        self, value: object, path: tuple[str, ...], depth: int, in_array: bool = False
    ) -> object:
        if self._nodes >= MAX_NODES or depth > MAX_DEPTH:
            return _marker(value)
        self._nodes += 1
        if type(value) is dict:
            return self._object(value, path, depth)
        if type(value) is list:
            return self._array(value, path, depth)
        return self._scalar(value, path, in_array)

    def _object(self, value: dict[Any, Any], path: tuple[str, ...], depth: int) -> object:
        if path not in self._view.prefixes:
            return _marker(value)
        written: dict[str, object] = {}
        counted = 0
        for key, item in value.items():
            below = path + (key,) if type(key) is str else None
            if below is not None and key != KEY_MARKER and below in self._view.reach:
                written[key] = self.value(item, below, depth + 1)
            else:
                counted += 1
        if counted:
            written[KEY_MARKER] = counted
        return written

    def _array(self, value: list[Any], path: tuple[str, ...], depth: int) -> object:
        if path not in self._view.prefixes:
            return _marker(value)
        written: list[object] = []
        for index, item in enumerate(value):
            if self._nodes >= MAX_NODES or depth + 1 > MAX_DEPTH:
                written.append(f"<redacted:array:{len(value) - index}>")
                break
            written.append(self.value(item, path, depth + 1, True))
        return written

    def _scalar(self, value: object, path: tuple[str, ...], in_array: bool) -> object:
        if in_array or path not in self._view.exact:
            return _marker(value)
        if type(value) is str:
            return value if _keepable_string(value) else _marker(value)
        if type(value) is bool or value is None:
            return value
        if type(value) is int:
            return value if abs(value) <= SAFE_INTEGER else _marker(value)
        if type(value) is float:
            return value if math.isfinite(value) else _marker(value)
        return _marker(value)


@dataclass(frozen=True)
class _Listed:
    """A tool as a `tools/list` result of this session listed it."""

    name: str
    declared: frozenset[str]
    kind: str | None = None
    whole: bool = True  # whether `declared` holds every property of the tool


def _is_clean(name: object) -> bool:
    """True for a name the tool-list door passes.

    A clean name is printable ASCII (U+0021..U+007E, with single spaces between such
    characters), at most MAX_NAME characters, with no `<` or `>` (so it is never spelled like a
    marker), and `one_line` leaves it unchanged. The length is checked before anything else.
    """
    return (
        type(name) is str
        and 0 < len(name) <= MAX_NAME
        and _CLEAN_NAME.fullmatch(name) is not None
        and "<" not in name
        and ">" not in name
        and one_line(name, MAX_NAME) == name
    )


def _keepable_string(value: str) -> bool:
    """A kept string is short and never starts like a marker, so a marker is always a marker."""
    return len(value) <= MAX_KEPT_STRING and not value.startswith("<redacted") and value != UNLISTED


def is_plain_identity(value: object) -> bool:
    """Whether `value` is a client or server name or version the recorder writes unchanged: an
    exact `str` of 1 to MAX_IDENTITY characters of its alphabet, starting with a letter or digit."""
    return (
        type(value) is str and len(value) <= MAX_IDENTITY and _IDENTITY.fullmatch(value) is not None
    )


def _identity(value: object, guarded: bool = False) -> object:
    """A client or server name or version: kept only when short and plain and, in a session
    with the guard on, without anything in the shape of a token."""
    if is_plain_identity(value) and not (guarded and TOKEN_SHAPE.search(value)):
        return value
    return _marker(value)


def _who(info: dict[Any, Any], guarded: bool) -> dict[str, object]:
    """The name and the version of a client or a server, through the identity door."""
    return {
        "name": _identity(info.get("name"), guarded),
        "version": _identity(info.get("version"), guarded),
    }


def _protocol(value: object) -> str:
    if type(value) is str and len(value) <= MAX_IDENTITY and _PROTOCOL.fullmatch(value):
        return value
    return "other"


def _method(value: object) -> str:
    return value if type(value) is str and value in KNOWN_METHODS else "other"


def _error_code(value: object) -> object:
    """A JSON-RPC error code: an integer in +-MAX_ERROR_CODE, else the marker of its type."""
    plain = type(value) is int
    return value if plain and abs(value) <= MAX_ERROR_CODE else _marker(value)


def _encoded_size(member: object) -> int | None:
    """The length in UTF-8 bytes of `member` as compact JSON; None when it cannot be made."""
    try:
        text = json.dumps(member, separators=(",", ":"), ensure_ascii=False)
        return len(text.encode("utf-8", "surrogatepass"))
    except (ValueError, TypeError, RecursionError):
        return None


def _declared_properties(schema: object) -> tuple[list[str], int, bool]:
    """The clean top-level property names of an input schema (at most MAX_PARAMS), how many names
    were left out for not being clean, and whether none was left out for any reason."""
    properties = schema.get("properties") if type(schema) is dict else None
    declared: list[str] = []
    unclean = 0
    if type(properties) is dict:
        for raw in properties:
            if not _is_clean(raw):
                unclean += 1
            elif raw not in declared and len(declared) < MAX_PARAMS:
                declared.append(raw)
    whole = type(properties) is not dict or len(declared) == len(properties)
    return declared, unclean, whole


def _content_summary(result: dict[Any, Any]) -> tuple[list[dict[str, object]], int]:
    content = result.get("content")
    blocks = content if type(content) is list else []
    summary: list[dict[str, object]] = []
    for block in blocks[:MAX_CONTENT_BLOCKS]:
        kind = block.get("type") if type(block) is dict else None
        text = block.get("text") if type(block) is dict else None
        data = block.get("data") if type(block) is dict else None
        length = len(text) if type(text) is str else len(data) if type(data) is str else 0
        summary.append(
            {
                "type": kind if type(kind) is str and kind in CONTENT_TYPES else "other",
                "len": length,
            }
        )
    return summary, max(0, len(blocks) - MAX_CONTENT_BLOCKS)


def _in_word(char: str) -> bool:
    """Whether `char`, one character or none, is a letter, a digit or an underscore."""
    return char == "_" or char.isalnum()


class _Names:
    """Clean names to look for in a text, kept by what each begins with: a whole run of letters,
    digits and underscores, or one other sign.

    A name can only begin where the text has the same run or sign, and there the text is compared
    by one look into a set for each length that a name with that beginning has. The time depends
    on the text and on MAX_NAME, not on how many names there are, and is cut off by a number of
    such looks.
    """

    def __init__(self, names: Iterable[str] = ()) -> None:
        self._names: set[str] = set()
        self._lengths: dict[str, set[int]] = {}
        for name in names:
            self.add(name)

    def __bool__(self) -> bool:
        return bool(self._names)

    def add(self, name: str) -> None:
        first = _WORD_OR_SIGN.match(name)
        if first is not None:
            self._names.add(name)
            self._lengths.setdefault(first[0], set()).add(len(name))

    def standing(self, text: str, end: int, budget: list[int]) -> Iterator[tuple[int, int] | None]:
        """The places `(start, stop)` where a name stands as a whole in the first `end` characters
        of `text`, in the order of their starts. Each look takes one from `budget[0]`; when none
        is left, None comes, and nothing after it.

        The character after them is looked at too: a name that goes on there is a longer one.
        """
        left = budget[0]
        for piece in _WORD_OR_SIGN.finditer(text, 0, end):
            start = piece.start()
            for length in self._lengths.get(piece[0], ()):
                if left <= 0:
                    budget[0] = 0
                    yield None
                    return
                left -= 1
                stop = start + length
                if stop > end or text[start:stop] not in self._names:
                    continue
                if not (_in_word(text[stop - 1]) and _in_word(text[stop : stop + 1])):
                    budget[0] = left
                    yield start, stop
                    left = budget[0]
        budget[0] = left

    def stand_in(
        self,
        text: str,
        end: int,
        budget: list[int],
        outside: tuple[list[int], int] = ([], 0),
        last: int | None = None,
    ) -> bool | None:
        """Whether a name stands as a whole in the first `end` characters of `text`, at a place
        that does not lie inside one of `outside`: the starts, in order, of places of one length.
        A place that starts after `last` is not known to be outside: from there on the answer is
        None, as it is when the budget ran out first."""
        starts, size = outside
        for found in self.standing(text, end, budget):
            if found is None:
                return None
            start, stop = found
            before = bisect.bisect_right(starts, start)
            if not before or starts[before - 1] + size < stop:
                return True if last is None or start <= last else None
        return False


def _error_text(error: object, result: object) -> tuple[list[tuple[str, int]], bool] | None:
    """The pieces of the text of an error, each with how many of its characters are read, and
    whether that is all of the text; None when the error holds text that is not read."""
    if error is not None:
        if type(error) is not dict:
            return None
        texts = [error.get("message")]
        whole = True
    else:
        content = result.get("content") if type(result) is dict else None
        blocks = [] if content is None else content
        if type(blocks) is not list or any(
            type(b) is not dict for b in blocks[:MAX_CONTENT_BLOCKS]
        ):
            return None
        texts = [
            block.get("text")
            for block in blocks[:MAX_CONTENT_BLOCKS]
            if block.get("type") == "text"
        ]
        whole = len(blocks) <= MAX_CONTENT_BLOCKS
    pieces: list[tuple[str, int]] = []
    left = MAX_ERROR_TEXT
    if any(text is not None and type(text) is not str for text in texts):
        return None
    for text in texts:
        if type(text) is str:
            size = min(len(text), left)
            whole = whole and size == len(text)
            left -= size
            pieces.append((text, size))
    return pieces, whole


_FACTS = ("words", "names_tool", "names_param", "names_called_tool")


def _called_places(
    called: str | None, pieces: list[tuple[str, int]]
) -> tuple[list[list[int]], bool] | None:
    """For each piece read, the starts of the places where the name `called` stands as a whole,
    and whether they are all of them (the budget did not run out first); None when the name cannot
    be looked for."""
    if called is None:
        return None
    names = _Names([called])
    budget = [MAX_LOOKUPS]
    places: list[list[int]] = []
    for text, end in pieces:
        found = list(names.standing(text, end, budget))
        places.append([place[0] for place in found if place is not None])
        if None in found:
            return places, False
    return places, True


def _text_facts(
    error: object,
    result: object,
    tools: _Names,
    tools_whole: bool,
    called: str | None,
    listed: _Listed | None,
) -> dict[str, object]:
    """What is written about the text of an error to a call of the tool named `called` (None when
    that name cannot be looked for), which is `listed` when the session registered it: see door 9
    of the module docstring."""
    read = _error_text(error, result)
    if read is None:
        return dict.fromkeys(_FACTS)
    pieces, whole = read
    words = sum(len(text[:end].split()) for text, end in pieces)
    found = _called_places(called, pieces)
    places, complete = ([], False) if found is None else found

    def known(found: bool, all_known: bool = True) -> bool | None:
        """True for a name found; false when none was and the whole text and every name were
        known; else not known."""
        return True if found else False if whole and all_known else None

    def named(names: _Names, all_known: bool, outside: bool) -> bool | None:
        """Whether one of `names` stands in the text; with `outside`, only at a place that does
        not lie inside one of the called name."""
        budget = [MAX_LOOKUPS]
        size = len(called or "")
        for number, (text, end) in enumerate(pieces):
            starts = places[number] if outside and number < len(places) else []
            # In a piece that is cut, a place of the called name may go on past the cut.
            last = end - size if outside and end < len(text) else None
            found = names.stand_in(text, end, budget, (starts, size), last)
            if found is not False:
                return found
        return known(False, all_known)

    other = named(tools, tools_whole, True) if tools else None
    if other is True and not complete:
        other = None  # without all the places of the called name, the tool may lie inside one
    itself = None if found is None else known(any(places), complete)
    param = None if listed is None else named(_Names(listed.declared), listed.whole, False)
    return {
        "words": words if whole or words >= MIN_CUT_WORDS else None,
        "names_tool": other,
        "names_param": param,
        "names_called_tool": itself,
    }


def _fit_tools(
    tools: list[dict[str, object]],
    params: dict[str, list[str]],
    params_unclean: dict[str, int],
    unclean: int,
) -> dict[str, object]:
    """The fields of a `tools` event that fit one line, shrunk in steps.

    The steps are: the per-tool counts of unclean properties go; then the property lists; then
    the tool names, which become a size marker. The tools stay registered whatever is written.
    """
    tail: dict[str, object] = {"unclean": unclean} if unclean else {}
    candidates: list[dict[str, object]] = [
        {
            "tools": tools,
            "params": params,
            **tail,
            **({"params_unclean": params_unclean} if params_unclean else {}),
        },
        {"tools": tools, "params": params, **tail},
        {"tools": tools, "params": TOO_LARGE, **tail},
        {"tools": _marker(tools), "params": TOO_LARGE, **tail},
    ]
    budget = MAX_LINE_BYTES - HEADER_ALLOWANCE
    for fields in candidates[:-1]:
        if len(json.dumps(fields, ensure_ascii=True, separators=(",", ":"))) <= budget:
            return fields
    return candidates[-1]


def _name_lists(names: Iterable[object]) -> list[list[str]]:
    """The strings among `names` in name order, split into lists that each fit one line."""
    lists: list[list[str]] = []
    room = 0
    for name in sorted({name for name in names if type(name) is str}):
        size = len(json.dumps(name, ensure_ascii=True)) + 1
        if not lists or size > room:
            lists.append([])
            room = MAX_LINE_BYTES - HEADER_ALLOWANCE
        lists[-1].append(name)
        room -= size
    return lists


def _ulid(milliseconds: int) -> str:
    """A ULID: 48 bits of time, 80 random bits, as 26 Crockford base32 characters."""
    value = ((milliseconds & (2**48 - 1)) << 80) | secrets.randbits(80)
    return "".join(_CROCKFORD[(value >> shift) & 31] for shift in range(125, -1, -5))


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _stamp(moment: datetime) -> str:
    moment = moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


class _Sentinel:
    """The type of `AMBIGUOUS` and `BLANK`."""

    __slots__ = ("_name",)

    def __init__(self, name: str) -> None:
        self._name = name

    def __repr__(self) -> str:
        return self._name


AMBIGUOUS = _Sentinel("AMBIGUOUS")
BLANK = _Sentinel("BLANK")
_JSON_SPACE = " \t\n\r"


def parse_message(text: str | bytes, *, line: bool = True) -> object:
    """Parse one line the way a strict reader would, or say what a lenient one could do with it.

    The result is the parsed JSON value when the line is strict UTF-8 without a byte order
    mark, is strict JSON with nothing after the value, has no repeated key at any depth (after
    escapes are decoded), no lone surrogate escape, no CR or LF anywhere but at the end of the
    line (a reader that splits on newlines would see several lines), no `NaN`, `Infinity` or
    `-Infinity`, no number that overflows to infinity, and is nested no deeper than the parser can
    read. Every other line is `AMBIGUOUS`:
    a lenient reader somewhere may take a message out of it, so `Recorder.message` stops pairing
    for its sender. A line that is empty or only JSON whitespace is `BLANK`, which
    `Recorder.message` ignores. With `line=False` the text is a whole body and not a line, and CR
    and LF may stand between its tokens; every other rule holds. An argument that is neither
    `str` nor `bytes` raises `TypeError`; no line raises anything.
    """
    if type(text) is bytes:
        try:
            text = text.decode("utf-8")
        except UnicodeDecodeError:
            return AMBIGUOUS
    if type(text) is not str:
        raise TypeError("a message is str or bytes")
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return AMBIGUOUS
    if not text.strip(_JSON_SPACE):
        return BLANK
    if line:
        body = text.rstrip("\r\n")
        if "\r" in body or "\n" in body:
            return AMBIGUOUS
    ambiguous = False

    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        nonlocal ambiguous
        result = dict(items)
        if len(result) != len(items):
            ambiguous = True
        return result

    def constant(name: str) -> None:
        nonlocal ambiguous
        ambiguous = True

    def number(literal: str) -> float:
        nonlocal ambiguous
        value = float(literal)
        if not math.isfinite(value):
            ambiguous = True
        return value

    try:
        value = json.loads(
            text, object_pairs_hook=pairs, parse_constant=constant, parse_float=number
        )
    except (ValueError, RecursionError):
        return AMBIGUOUS
    if ambiguous or ("\\u" in text and _has_lone_surrogate(value)):
        return AMBIGUOUS
    return value


_SURROGATE = re.compile("[\ud800-\udfff]")


def _has_lone_surrogate(value: object) -> bool:
    """True when a string or key anywhere in `value` holds a surrogate code point, which only a
    lone surrogate escape can put there (a valid pair decodes to one character)."""
    stack = [value]
    while stack:
        item = stack.pop()
        if type(item) is str:
            if _SURROGATE.search(item):
                return True
        elif type(item) is dict:
            stack.extend(item.keys())
            stack.extend(item.values())
        elif type(item) is list:
            stack.extend(item)
    return False


def fold(text: str) -> str:
    """The one definition of "look-alike": two keys look alike when their folds are equal.

    The fold is NFKC, then upper-casing and case folding (so a dotless i is an i), then removal
    of every character that is not a letter, a digit or an underscore.
    """
    return "".join(
        char
        for char in unicodedata.normalize("NFKC", text).upper().casefold()
        if char.isalnum() or char == "_"
    )


class _Folds:
    """The folds of the keys of one message, each made once. Normalizing takes time by the square
    of the length for some texts, and holds the interpreter lock, so a key that is too long is
    not folded; and since the time for many short ones adds up, no other key is after
    MAX_FOLDED_KEYS characters. What was folded once is known to the end of the message, and what
    was refused is refused to the end, so a mapping that is read twice is read the same."""

    def __init__(self) -> None:
        self._known: dict[str, str] = {}
        self._left = MAX_FOLDED_KEYS

    def of(self, key: str) -> str | None:
        """The fold of `key`, None when it is not folded and may look like any other."""
        if len(key) > MAX_FOLDED:
            return None
        found = _READ_FOLDS.get(key) or self._known.get(key)
        if found is None:
            self._left -= len(key)
            if self._left < 0:
                return None
            found = self._known[key] = fold(key)
        return found


def lookalike(mapping: dict[Any, Any], names: tuple[str, ...], folds: _Folds | None = None) -> bool:
    """True when a key of `mapping` is not one of `names` but folds to one of them, or is not
    folded (see `_Folds`; without `folds` the mapping counts as a message of its own)."""
    folds = _Folds() if folds is None else folds
    folded = {_READ_FOLDS.get(name) or fold(name) for name in names}
    for key in mapping:
        if type(key) is not str:
            return True
        if key in names:
            continue
        found = folds.of(key)
        if found is None or found in folded:
            return True
    return False


_REQUEST_KEYS = {
    "tools/call": ("name", "arguments", "_meta"),
    "initialize": ("protocolVersion", "clientInfo", "capabilities"),
}
_CLIENT_INFO_KEYS = ("name", "version")
_RESULT_KEYS = {
    "tools/list": ("tools",),
    "initialize": ("serverInfo", "protocolVersion", "capabilities"),
    "tools/call": ("structuredContent", "content", "isError"),
}


def _request_params_plain(message: dict[Any, Any], folds: _Folds) -> bool:
    """False when a client request's `params` is read by the recorder and is of the wrong type
    or has a look-alike of a key it reads."""
    method = message["method"]
    names = _REQUEST_KEYS.get(method)
    if names is None or "params" not in message:
        return True
    params = message["params"]
    if type(params) is not dict:
        return False
    if lookalike(params, names, folds):
        return False
    info = params.get("clientInfo")
    return not (
        method == "initialize" and type(info) is dict and lookalike(info, _CLIENT_INFO_KEYS, folds)
    )


def _result_lookalike(method: str, result: dict[Any, Any], folds: _Folds) -> bool:
    """True when a result has a key that looks like one that chooses how it is read."""
    names = _RESULT_KEYS.get(method)
    if names is None:
        return False
    if lookalike(result, names, folds):
        return True
    info = result.get("serverInfo")
    if method != "initialize" or type(info) is not dict:
        return False
    return lookalike(info, _CLIENT_INFO_KEYS, folds)


CLIENT_INFO_META = "io.modelcontextprotocol/clientInfo"
PROTOCOL_META = "io.modelcontextprotocol/protocolVersion"
SERVER_INFO_META = "io.modelcontextprotocol/serverInfo"
_READ_KEYS = {"_meta", CLIENT_INFO_META, PROTOCOL_META, SERVER_INFO_META, *_CLIENT_INFO_KEYS}
# The folds of the keys that are read, which cost a message nothing.
_READ_FOLDS = {
    key: fold(key) for key in _READ_KEYS.union(*_REQUEST_KEYS.values(), *_RESULT_KEYS.values())
}
_AMBIGUOUS: Any = object()


def _meta_identity(
    container: dict[Any, Any],
    info_key: str,
    info_field: str,
    protocol_key: str | None,
    guarded: bool,
    folds: _Folds,
) -> dict[str, object] | None:
    """The identity fields that `container["_meta"]` carries, through the identity and
    protocol doors; None when it is not a carrier; `_AMBIGUOUS` when nothing can be read from it.

    `container` is a request's `params` or a response's `result`. It is ambiguous when it has
    a key that looks like `_meta` without being it, when `_meta` is not an exact `dict`, when
    `_meta` has a key that looks like an identity key without being it, or when the info is not
    an exact `dict` or has a key that looks like `name` or `version` without being it. A
    `_meta` with none of the identity keys and no look-alike of them is not a carrier.
    """
    if lookalike(container, ("_meta",), folds):
        return _AMBIGUOUS
    if "_meta" not in container:
        return None
    meta = container["_meta"]
    if type(meta) is not dict:
        return _AMBIGUOUS
    keys = (info_key,) if protocol_key is None else (info_key, protocol_key)
    if lookalike(meta, keys, folds):
        return _AMBIGUOUS
    fields: dict[str, object] = {}
    if info_key in meta:
        info = meta[info_key]
        if type(info) is not dict or lookalike(info, _CLIENT_INFO_KEYS, folds):
            return _AMBIGUOUS
        fields[info_field] = _who(info, guarded)
    if protocol_key is not None and protocol_key in meta:
        fields["protocol"] = _protocol(meta[protocol_key])
    return fields or None


_NO_ALLOWLIST = Allowlist.empty()
_NO_VIEW = _View(frozenset(), frozenset(), frozenset())


_CANONICAL_ID_TEXT = re.compile(r"[!-~]|[!-~][ -~]{0,126}[!-~]")


def id_kind(raw: object) -> str | None:
    """ "int" or "str" for an id that pairing accepts, else None.

    A canonical id is an integer with 0 <= id < 2**31 (not a bool) or a string of 1 to 128
    characters in U+0020..U+007E that neither starts nor ends with a space. Nothing else is
    canonical: peers disagree on floats, on
    out-of-range integers, and on every other string.
    """
    if type(raw) is bool:
        return None
    if type(raw) is int:
        return "int" if 0 <= raw < MAX_ID else None
    if type(raw) is str and len(raw) <= MAX_ID_TEXT and _CANONICAL_ID_TEXT.fullmatch(raw):
        return "str"
    return None


# What `_classify` says of a message: its shape and "", or None and why it is not plain.
_Shape = tuple[str | None, str]


@dataclass
class _Written:
    """The id written for a request of an exchange, and how many answers to it are to come."""

    text: object
    waiting: int = 1


@dataclass
class _Pending:
    method: str
    started: float | None
    call: bool = False
    tool: str | None = None
    called: str | None = None  # the name the call asked for, when it can be looked for in a text
    shown: str | None = None  # the name written on the call and its answer, if it has one
    ambiguous: bool = False
    outstanding: int = 1


@dataclass
class _Requests:
    """What pairing knows of the requests of one side or, for a client over HTTP, of one
    exchange, which alone has `ids`."""

    pending: dict[int | str, _Pending] = field(default_factory=dict)
    kind: str | None = None  # of their ids, None while nothing was tracked
    gap: dict[str, object] | None = None  # why nothing more is paired
    ids: dict[int | str, _Written] | None = None


class Recorder:
    """Writes one session as JSONL under `<directory>/sessions/<session_id>.jsonl`.

    `message` takes each JSON-RPC message as it is relayed, in either direction, and never
    raises. Only the doors in the module docstring let outside text through. A kept string is
    written with `ensure_ascii`, so the file is ASCII and a lone surrogate is written as a
    `\\ud800`-style escape: it neither crashes the writer nor is replaced, and it round-trips.

    The constructor raises `ValueError` only for a caller error: a salt shorter than 16 bytes, a
    `transport` other than "stdio" and "http", or a `token_param` that is neither None nor a
    string that is not empty. With `token_param`, the argument of that name is never written, nor
    a name or version in a token's shape (see "The token parameter" in the module docstring), and
    the names in `guarded_tools` are written as the tools the guard holds calls to; without it
    they are not. `shared=True` marks a recording that several clients can be in. `full` says that
    the file reached `max_file_bytes`, after which nothing but the closing event and the words of
    lost guarded messages is written; the HTTP proxy then goes on in a new recording. `failed`
    says that a write failed, after which the same holds but for the words. `room` is asked before
    each event but a note, the closing one and such a word whether so many bytes may be written;
    `no_room` says that it refused one, after which no other is written. The words are not asked
    of `room`: they go into a reserve of at most `LOST_RESERVE` bytes of each file (a quarter of
    a small one), so a spent budget can be passed by that much for each file that is open, and
    by no more. `flush` puts what was written on the disk, for a caller that must know that it is
    there; nothing else does.
    `written` is the size of the file. An unusable directory of any kind never raises; the
    recorder then only counts dropped events. After a failed write the next line starts on a new
    line, so a torn line stands alone (a blank line is possible). There is no parameter for
    headers, URLs, environment variables or a command line.
    """

    def __init__(
        self,
        directory: Path,
        *,
        salt: bytes,
        allowlist: Allowlist = _NO_ALLOWLIST,
        clock: Callable[[], datetime] = _utc_now,
        monotonic: Callable[[], float] = time.monotonic,
        max_file_bytes: int = 64 * 1024 * 1024,
        transport: Literal["stdio", "http"] = "stdio",
        token_param: str | None = None,
        guarded_tools: Iterable[str] = (),
        shared: bool = False,
        room: Callable[[int], bool] | None = None,
    ) -> None:
        if not isinstance(salt, bytes) or len(salt) < MIN_SALT_BYTES:
            raise ValueError(f"the salt must be at least {MIN_SALT_BYTES} bytes")
        if not isinstance(transport, str) or transport not in TRANSPORTS:
            raise ValueError("the transport must be 'stdio' or 'http'")
        if token_param is not None and (type(token_param) is not str or not token_param):
            raise ValueError("the token parameter must be None or a string that is not empty")
        self._token_param = token_param
        self._token_fold = None if token_param is None else fold(token_param)
        self._salt = salt
        self._allowlist = allowlist
        self._clock = clock
        self._monotonic = monotonic
        self._max_file_bytes = max_file_bytes
        self._room = room
        self._no_room = False
        self._views: dict[str | None, _View] = {}
        self._tools: dict[str, _Listed] = {}
        self._guard_names: frozenset[str] = frozenset()  # of `guard` events written whole
        self._requested: dict[str, _Requests] = {side: _Requests() for side in _SIDES}
        self._exchanges: dict[int, _Requests] = {}
        self._asking: _Requests | None = None  # of the exchange whose message is recorded now
        self._held = 0  # how many `ids` all exchanges have together
        self._unanswered: set[object] = set()  # written ids that no other request may have
        self._tool_names = _Names()  # the names of `_tools`
        self._tools_whole = True  # whether every tool that was listed is in `_tools`
        self._lost: dict[str, int] = {side: 0 for side in _SIDES}
        self._identified: dict[str, bool] = {side: False for side in _SIDES}
        self._id_numbers: dict[bytes, int] = {}
        self._next_number = 0
        self._seq = 0
        self._written = 0
        self._requests = 0
        self._responses = 0
        self._dropped = 0
        self._closed = False
        self._last_stamp = ""
        self._next_stamp: str | None = ""
        self._failed = False
        self._out_of_files = False
        self._truncated = False
        self._torn = False
        self._guard_fields: dict[str, object] = {}
        self._guard_calls = False  # the fields go on the events of `tools/call` requests only
        self._lose_words = True  # a message with a word that is not written is told as lost
        self._word_missing = False  # a word was not written, and the caller said it would tell it
        self._whole = False  # the message is written as a whole request or not at all
        self._removed = False  # somebody removed, moved or changed the file: `flush` found it
        self._request_written = False  # the last message is in the file so, with its word
        self._wrote = False  # the event of the last `_write` is in the file (not as a marker)
        self._guard_unwritten = 0  # words of lost messages that could not be written
        self._unsaid = 0  # messages of the client that are in no file and have no word there
        self._sender: str | None = None  # of the message that `message` is recording now
        self._told_plain = {side: False for side in _SIDES}  # the first lost event of a side
        # What only the lost events of guarded messages may use of the file.
        self._reserve = 0 if token_param is None else min(LOST_RESERVE, max_file_bytes // 4)
        self._folds = _Folds()  # of the message that is recorded now
        self._file: Any = None
        directory = Path(directory)
        self.session_id = "s_" + _ulid(self._milliseconds())
        self.path = directory / "sessions" / f"{self.session_id}.jsonl"
        try:
            self._open(directory)
        except (OSError, ValueError) as error:
            self._failed = True
            self._out_of_files = getattr(error, "errno", None) in (errno.EMFILE, errno.ENFILE)
        start: dict[str, object] = {
            "v": FORMAT_VERSION,
            "vetlayer": __version__,
            "transport": transport,
        }
        if shared is True:
            start["shared"] = True
        if token_param is not None:
            start["guard"] = True
        self._write("session_start", start)
        if token_param is not None:
            kept: set[str] = set()
            for names in _name_lists(guarded_tools):
                if self._write("guard", {"tools": names}):
                    kept.update(name for name in names if _is_clean(name))
            self._guard_names = frozenset(kept)

    @property
    def dropped(self) -> int:
        """How many events were not written."""
        return self._dropped

    @property
    def full(self) -> bool:
        """Whether the file reached its cap: only the closing event, and the words of lost guarded
        messages up to the end of their reserve, are still written."""
        return self._truncated

    @property
    def failed(self) -> bool:
        """Whether a write failed or there is no file: only the closing event is still tried."""
        return self._failed

    @property
    def out_of_files(self) -> bool:
        """Whether there is no file because the process or the system has too many open."""
        return self._out_of_files

    @property
    def no_room(self) -> bool:
        """Whether `room` refused an event: only notes, the closing event and the words of lost
        guarded messages (which are not asked of `room`) are still written."""
        return self._no_room

    @property
    def written(self) -> int:
        """How many bytes of whole lines are in the file."""
        return self._written

    def _milliseconds(self) -> int:
        try:
            return int(self._clock().timestamp() * 1000)
        except Exception:
            return int(time.time() * 1000)

    def _open(self, directory: Path) -> None:
        """Create the directories and the session file; raise OSError when that is not possible."""
        sessions = directory / "sessions"
        _make_private_directory(directory)
        _make_private_directory(sessions)
        for _ in range(8):
            try:
                descriptor = os.open(
                    self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_APPEND, _PRIVATE_FILE
                )
            except FileExistsError:
                self.session_id = "s_" + _ulid(self._milliseconds())
                self.path = sessions / f"{self.session_id}.jsonl"
                continue
            try:
                self._file = os.fdopen(descriptor, "ab", buffering=0)
            except BaseException:
                os.close(descriptor)
                raise
            return
        raise FileExistsError("could not find an unused session id")

    # Writing

    def _line(self, kind: str, fields: dict[str, object]) -> bytes:
        try:
            stamp: str | None = max(_stamp(self._clock()), self._last_stamp)
        except Exception:
            stamp = None
        self._next_stamp = stamp
        event: dict[str, object] = {
            "t": stamp,
            "session": self.session_id,
            "seq": self._seq,
            "kind": kind,
            **fields,
        }
        line = json.dumps(event, ensure_ascii=True, separators=(",", ":")) + "\n"
        return line.encode("ascii")

    def _emit(self, data: bytes) -> None:
        """Write one whole line; any error marks the file as failed and is raised.

        After an error the file may end in half a line, so the next line starts on a new one.
        """
        if self._torn:
            data = b"\n" + data
        try:
            if self._file is None:
                raise OSError("no session file")
            view = memoryview(data)
            while view:
                count = self._file.write(view)
                if not count:
                    raise OSError("short write")
                view = view[count:]
        except Exception:
            self._failed = True
            self._torn = True
            raise
        self._torn = False
        self._seq += 1
        self._written += len(data)
        if self._next_stamp is not None:
            self._last_stamp = self._next_stamp

    def _write(self, kind: str, fields: dict[str, object], *, final: bool = False) -> bool:
        """Write one event, or count it as dropped; never raises. True when the event is in the
        file just as it was given, with no field shrunk to a marker.

        After the first failed write, or once the file is full or an event had no room, events
        are only counted. The closing event (`final`) is always tried once, and room is left for
        a note.
        """
        if self._guard_fields:
            if not self._guard_calls:
                fields, self._guard_fields = {**fields, **self._guard_fields}, {}
            elif kind == "request" and fields.get("method") == "tools/call":
                fields = {**fields, **self._guard_fields}
        written = self._put(kind, fields, final=final)
        if written and self._sender == "client" and kind == "request" and "guard" in fields:
            self._request_written = True
        if written or self._wrote or final or self._sender != "client":
            return written
        # A message of the client is in no file.
        has_word = kind in _WORD_KINDS and fields.get("guard") in GUARD_WORDS
        if not self._lose_words:
            self._word_missing = True  # the caller tells it again, or owes what is missing
        elif has_word:
            self._lost["client"] += 1  # a lost message of the client, told by its word below
            self._lose_word(fields["guard"], fields.get("cause"))
        else:
            self._unsaid += 1
        return written

    def _lose_word(self, word: object, cause: object) -> None:
        """Write that a message of the client, of which the guard decided `word`, was lost: one
        event, with the word and the cause of a refusal, and nothing of the message. It has room
        of its own in the file; if it does not fit, or the file failed, it is only counted."""
        found: dict[str, object] = {"from": "client", "reason": "lost", "guard": word}
        if word == "refused" and type(cause) is str and cause in GUARD_CAUSES:
            found["cause"] = cause
        self._put("other", found, reserved=True)
        if not self._wrote:
            self._guard_unwritten += 1

    def _put(
        self, kind: str, fields: dict[str, object], *, final: bool = False, reserved: bool = False
    ) -> bool:
        """`_write` after the guard's fields are in. A `reserved` event is a lost event of a
        guarded message: it is not asked of the room, not stopped by a full file, and it may use
        the reserve of the file. With `whole` (see `message`), no other event than a request is
        written, and none with a field shrunk."""
        self._wrote = False
        whole_only = self._whole and not reserved
        if whole_only and kind != "request":
            self._dropped += 1
            return False
        spared = final or reserved or kind == "note"  # from the question whether there is room
        stopped = self._failed if reserved else self._failed or self._truncated
        if not final and (stopped or (self._no_room and not spared)):
            self._dropped += 1
            return False
        try:
            data = self._line(kind, fields)
            whole = len(data) <= MAX_LINE_BYTES
            if len(data) > MAX_LINE_BYTES:
                if whole_only:
                    self._dropped += 1
                    return False
                shrunk = {k: TOO_LARGE if k in _SHRINKABLE else v for k, v in fields.items()}
                data = self._line(kind, shrunk)
                if len(data) > MAX_LINE_BYTES:
                    self._dropped += 1
                    return False
            if self._room is not None and not spared and not self._room(len(data)):
                self._no_room = True
                self._dropped += 1
                return False
            keep = 0 if reserved else self._reserve
            marker = False
            if not final and self._written + len(data) + TAIL_RESERVE + keep > self._max_file_bytes:
                self._dropped += 1
                if reserved:
                    return False
                self._truncated = True
                data = self._line("truncated", {})
                whole = False
                marker = True
            self._emit(data)
            self._wrote = not marker  # only now: a write that the disk refused wrote nothing
            return whole
        except Exception:
            self._dropped += 1
            return False

    # Entry points

    def message(
        self,
        sender: Literal["client", "server", "proxy"],
        message: object,
        *,
        guard: str | None = None,
        cause: str | None = None,
        exchange: int | None = None,
        lose_word: bool = True,
        whole: bool = False,
    ) -> None:
        """Record one parsed JSON-RPC message, or each item of a batch. Never raises.

        A message with a `guard` word that cannot be written is told as lost, with its word and
        nothing else of it (see `lost`), unless `lose_word` is False: the caller says it will
        tell the message again and owes the word then.

        With `whole`, a message of the client is written only as the event of a plain request with
        nothing missing in it. One that is not plain or does not fit in a line is then one that
        cannot be written. It is for a single message; `request_written` says what became of it.

        `message` may be `AMBIGUOUS` (see `parse_message`). `guard` and `cause` say what the
        proxy's guard decided about a client's line, and the sender `"proxy"` is for a response
        the proxy wrote to the client itself; see "The guard" in the module docstring.
        `exchange` is the number of the HTTP request that the message came in or was answered
        on; see "Exchanges" there. A recording has a number for every message or for none.
        """
        self._request_written = False
        try:
            if self._closed:
                self._dropped += 1
                return
            if type(sender) is not str:
                self._dropped += 1
                return
            side = sender if sender in _SIDES else "other"
            if message is BLANK:
                return
            self._folds = _Folds()
            self._sender = sender
            self._lose_words = lose_word is not False
            self._word_missing = False
            self._whole = whole is True and sender == "client"
            self._guard_fields = self._guard_door(sender, guard, cause)
            self._enter(exchange, keep=side == "client")
            if sender == _PROXY:
                self._own(message)
                return
            if message is AMBIGUOUS:
                self._stop_pairing(side, "parse")
                self._write("other", {"from": side})
                return
            batch = type(message) is list and bool(message)
            if batch:
                self._whole = False
            items = message if batch else [message]
            if batch and side == "client":
                # First, so that nothing else of the batch has a say in what is plain, and it is
                # the same whether the shapes are decided at once or one by one.
                for item in items[:MAX_BATCH]:
                    if type(item) is dict and type(item.get("method")) is str:
                        _request_params_plain(item, self._folds)
            shapes: list[_Shape | None] = [None] * len(items[:MAX_BATCH])
            if batch and self._guard_fields:
                shapes = self._batch_shapes(side, items[:MAX_BATCH])  # type: ignore[assignment]
                self._guard_calls = any(
                    shape[0] == "request" and item["method"] == "tools/call"
                    for shape, item in zip(shapes, items, strict=False)  # type: ignore[index]
                )
            for item, shape in zip(items, shapes, strict=False):
                try:
                    self._handle(side, item, batch, shape)
                except Exception:
                    self._stop_pairing(side, "shape")
                    self._dropped += 1
                    self._unsaid += side == "client"
            if len(items) > MAX_BATCH:
                self._stop_pairing(side, "batch")
                self._dropped += len(items) - MAX_BATCH
                self._unsaid += (len(items) - MAX_BATCH) * (side == "client")
            if batch:
                self._request_written = False  # it says nothing of one of many
        except Exception:
            self._dropped += 1
            if self._sender == "client":
                # A fault outside the items: the message is in no file. The caller that tells it
                # again owes it; any other is counted as unsaid.
                if self._lose_words:
                    self._unsaid += 1
                else:
                    self._word_missing = True
        finally:
            self._guard_fields = {}
            self._guard_calls = False
            self._whole = False
            self._sender = None
            self._asking = None

    def _batch_shapes(self, side: str, items: list[Any]) -> list[_Shape]:
        """The shape of each item of a batch, decided before any of them is written.

        The guard's fields go on the calls of a batch, so which items are calls must be known
        before the first event is written, and `_handle` writes each item in the shape decided
        here. The items are read in order, as they are without the guard: the kind of the first
        tracked id is the kind every later id must have, an item that is not plain stops the
        tracking, and nothing new is tracked at the pending limit. The limit is looked at once,
        for the whole batch.
        """
        requests = self._requests_of(side)
        kind = requests.kind if requests is not None else None
        tracking = self._tracks(side)
        shapes = []
        for item in items:
            shape = self._classify(side, item, True, kind)
            shapes.append(shape)
            if shape[0] is None:
                tracking = False
            elif shape[0] == "request" and tracking and kind is None:
                kind = id_kind(item["id"])
        return shapes

    def _guard_door(self, sender: str, guard: object, cause: object) -> dict[str, object]:
        """The `guard` and `cause` fields for a message: a word of
        `GUARD_WORDS` on a client's message and, beside `refused`, a cause of `GUARD_CAUSES`.
        Anything else that was given is left out, and the message is counted once in
        `dropped`."""
        fields: dict[str, object] = {}
        left_out = False
        if sender == "client" and type(guard) is str and guard in GUARD_WORDS:
            fields["guard"] = guard
        elif guard is not None:
            left_out = True
        if cause is not None:
            if fields.get("guard") == "refused" and type(cause) is str and cause in GUARD_CAUSES:
                fields["cause"] = cause
            else:
                left_out = True
        if left_out:
            self._dropped += 1
        return fields

    def _own(self, message: object) -> None:
        """Record a message the proxy wrote to the client itself. A plain response is paired
        against the client's requests, as a server's is; anything else is an `other` event,
        and it stops nobody's pairing."""
        if self._classify(_PROXY, message, False, None)[0] == "response":
            self._response(_PROXY, message)  # type: ignore[arg-type]
        else:
            self._write("other", {"from": _PROXY})

    def lost(
        self,
        side: str,
        *,
        exchange: int | None = None,
        guard: str | None = None,
        cause: str | None = None,
        count: int = 1,
    ) -> None:
        """Say that something `side` sent could not be handed over whole. Never raises.
        `count` is how many lines were lost, without a word (a `count` that is not a positive
        `int` is 1); a lost message with a word is one. A lost message of the client without a
        word is counted in `session_end.guard_unsaid`, of a session with a `token_param`; one of
        the server is not.

        The caller reports a line it dropped, cut or could not read, since a peer may have
        served it. It writes an `other` event with `reason` `"lost"` the first time for a side and
        only counts later ones (`session_end` has the counts), and stops pairing for that side,
        of a client in an `exchange` for that exchange alone.

        With a `token_param`, a lost message of the client that the guard decided about is told
        with its word (`guard`, and `cause` beside `refused`): one `other` event for each, and
        nothing of the message. It has room of its own, see `_lose_word`. A `guard` that is not a
        word of `GUARD_WORDS`, and any other side, is a lost message without one.
        A caller that skips a line without calling `lost` breaks the pairing rule. A `side` that
        is not exactly `"client"` or `"server"` is counted in `dropped`. Does nothing after
        `close`.
        """
        try:
            if self._closed:
                return
            if type(side) is not str or side not in _SIDES:
                self._dropped += 1
                return
            worded = (
                self._token_param is not None
                and side == "client"
                and type(guard) is str
                and guard in GUARD_WORDS
            )
            many = 1 if worded or type(count) is not int or count < 1 else count
            self._lost[side] += many
            self._enter(exchange, keep=side == "client")
            self._stop_pairing(side, "lost")
            if worded:
                self._lose_word(guard, cause)
            else:
                self._unsaid += many * (side == "client")
                if not self._told_plain[side]:
                    self._told_plain[side] = True
                    self._write("other", {"from": side, "reason": "lost"})
        except Exception:
            self._dropped += 1
        finally:
            self._asking = None

    @property
    def word_missing(self) -> bool:
        """Whether the last `message` with `lose_word` False had a word that was not written."""
        return self._word_missing

    @property
    def request_written(self) -> bool:
        """Whether the last `message` is in the file as the event of a request, whole and with the
        word of the guard. False after a batch, and after one that had no word. What was written is
        not on the disk before `flush`."""
        return self._request_written

    @property
    def removed(self) -> bool:
        """Whether `flush` found that somebody removed, moved, emptied or cut the file, or added
        to it. Only `flush` looks."""
        return self._removed

    def flush(self) -> bool:
        """Have the disk take what was written (`os.fsync`); whether that is done. When it cannot
        be, `failed` holds as after a write that failed. Never raises. A file that somebody removed
        or moved, or whose folder was, is no recording any more: no report looks where it is. That
        is no success either, but no fault of the disk, so `removed` holds then and not `failed`.
        The same when another file, or a link, has its name, and when the file has not the size of
        what was written, for somebody emptied it, cut it short or added to it. Only the size is
        looked at, so a file that was cut and filled up again to the same size is not noticed. A
        folder that is reached through a link is fine. On macOS the drive can still have the bytes
        in a cache of its own, and the entry of a new file in its folder is not flushed."""
        try:
            if self._closed or self._failed:
                return False
            descriptor = self._file.fileno()
            os.fsync(descriptor)
            try:
                there = os.lstat(self.path)  # as the report opens it, which follows no link
            except FileNotFoundError:
                there = None
            opened = os.fstat(descriptor)
            whole = opened.st_size == self._written  # nobody emptied it, cut it or added to it
            self._removed = there is None or not os.path.samestat(opened, there) or not whole
            return not self._removed
        except Exception:
            self._failed = True
            return False

    @property
    def guard_unwritten(self) -> int:
        """How many words of lost messages of the guard could not be written."""
        return self._guard_unwritten

    def guard_incomplete(self, count: int = 1) -> None:
        """Say that `count` messages that the guard decided about are missing from this
        recording, and their words could not be written, so the counts of guarded calls are not
        complete. `session_end` says it. Never raises; only a positive `int` is taken, and only
        with a `token_param`."""
        try:
            if (
                not self._closed
                and self._token_param is not None
                and type(count) is int
                and count > 0
            ):
                self._guard_unwritten += count
        except Exception:
            self._dropped += 1

    def finish(self, exchange: int) -> None:
        """Forget what the client asked in this exchange: nothing answers it any more. The caller
        owes this for every number it gave. Never raises; does nothing for one it did not give."""
        try:
            requests = self._exchanges.pop(exchange, None)
        except TypeError:
            return
        if requests is not None and requests.ids is not None:
            self._held -= len(requests.ids)

    def note(
        self, what: str, *, stopped: datetime | None = None, missed: int | None = None
    ) -> None:
        """Write one `note` event naming something the proxy itself did. Never raises.

        `what` must be one of NOTES. `recording_started_again` must have both `stopped`, exactly a
        `datetime`, which is written in the form of `t`, and `missed`, exactly an `int` that is
        not negative; no other note may have one of them. Anything else is not written and is
        counted in `dropped`. Nothing from either peer is involved, so the event needs no door.
        Does nothing after `close`.
        """
        try:
            if self._closed:
                return
            known = type(what) is str and what in NOTES
            if known and what == _STARTED_AGAIN:
                known = type(stopped) is datetime and type(missed) is int and missed >= 0
                more = {"stopped": _stamp(stopped), "missed": missed} if known else {}
            else:
                known = known and stopped is None and missed is None
                more = {}
            if known:
                self._write("note", {"what": what, **more})
            else:
                self._dropped += 1
        except Exception:
            self._dropped += 1

    def close(
        self,
        reason: Literal["close", "timeout", "error"] = "close",
        guard_passed_on: int | None = None,
    ) -> None:
        """Write the closing event and release the file. Never raises; later calls do nothing.

        `guard_passed_on` is the number of `tools/call` lines the proxy's guard passed on in the
        session. It is written last, only in a session recorded with the guard on and only when
        it is exactly an int from 0 to MAX_GUARD_PASSED_ON; any other value given is not written
        and is counted once in `dropped`."""
        if self._closed:
            return
        self._closed = True
        try:
            count: dict[str, object] = {}
            if guard_passed_on is not None:
                if (
                    self._token_param is not None
                    and type(guard_passed_on) is int
                    and 0 <= guard_passed_on <= MAX_GUARD_PASSED_ON
                ):
                    count = {"guard_passed_on": guard_passed_on}
                else:
                    self._dropped += 1
            ending: dict[str, object] = {
                "reason": reason if type(reason) is str and reason in _REASONS else "error",
                "requests": self._requests,
                "responses": self._responses,
                "dropped": self._dropped,
                "pairing_stopped": {side: self._requested[side].gap for side in _SIDES},
                "lost": dict(self._lost),
            }
            if self._token_param is not None:
                ending["guard_unsaid"] = self._unsaid
            if self._guard_unwritten:
                ending["guard_unwritten"] = self._guard_unwritten
            self._write("session_end", {**ending, **count}, final=True)
        except Exception:
            self._dropped += 1
        try:
            if self._file is not None:
                self._file.close()
        except Exception:
            pass

    # Classifying a message

    def _handle(self, side: str, message: object, batch: bool, decided: _Shape | None) -> None:
        """Write one message, in the shape `decided` for it or, with None, in the one it has
        now."""
        requests = self._requests_of(side)
        kind = requests.kind if requests is not None else None
        shape, cause = decided or self._classify(side, message, batch, kind)
        if shape is None:
            self._stop_pairing(side, cause)
            self._write("other", {"from": side})
        elif shape == "request":
            self._request(side, message)  # type: ignore[arg-type]
        elif shape == "notification":
            self._write(
                "notification",
                {"from": side, "method": _method(message["method"])},  # type: ignore[index]
            )
        else:
            self._response(side, message)  # type: ignore[arg-type]

    def _enter(self, exchange: int | None, *, keep: bool) -> None:
        """Look for the client's requests in this exchange until the message is recorded; `keep`
        what is noted of an exchange that is new."""
        if exchange is None:
            return
        found = self._exchanges.get(exchange)
        if found is None:
            found = _Requests(ids={})
            if keep:
                self._exchanges[exchange] = found
        self._asking = found

    def _requests_of(self, side: str | None) -> _Requests | None:
        """Where the requests of `side` are looked for now; None when it is not a side."""
        if side == "client" and self._asking is not None:
            return self._asking
        return self._requested.get(side)  # type: ignore[arg-type]

    def _stop_pairing(self, side: str, cause: str) -> None:
        """Stop pairing the responses to `side`'s requests for the rest of the session or, for a
        client in an exchange, of the exchange."""
        requests = self._requests_of(side)
        if requests is not None and requests.gap is None:
            requests.gap = {"seq": self._seq, "cause": cause}

    def _classify(self, side: str, message: object, batch: bool, kind: str | None) -> _Shape:
        """The shape of a plain message, else `(None, cause)`. `kind` is the kind of the ids of
        `side`, None while it is open.

        A plain message gives `"request"`, `"notification"` or `"response"` and an empty cause.

        Plain is defined narrowly: an exact `dict` whose every key is one of `jsonrpc`, `id`,
        `method`, `params`, `result`, `error`; `jsonrpc` exactly `"2.0"`; and exactly one of a
        request (a `str` method, an id canonical for the side, no result or error), a
        notification (a `str` method, no `id` key, no result or error) and a response (no
        method, an `id` key, exactly one of result and error). A client's `tools/call` and
        `initialize` request must also have no key in `params` (or in `clientInfo`) that is not
        one the recorder reads but looks like one.
        """
        if type(message) is not dict:
            return None, "batch" if batch else "shape"
        for key in message:
            if type(key) is not str or key not in _MESSAGE_KEYS:
                return None, "keys"
        version = message.get("jsonrpc")
        if type(version) is not str or version != "2.0":
            return None, "shape"
        has_result = "result" in message
        has_error = "error" in message
        if "method" in message:
            if type(message["method"]) is not str or has_result or has_error:
                return None, "shape"
            if "id" not in message:
                return "notification", ""
            this = id_kind(message["id"])
            if this is None:
                return None, "id"
            if kind not in (None, this):
                return None, "kind"
            if side == "client" and not _request_params_plain(message, self._folds):
                return None, "lookalike" if type(message.get("params")) is dict else "shape"
            return "request", ""
        if "id" in message and has_result != has_error:
            return "response", ""
        return None, "shape"

    def _view(self, tool: str | None) -> _View:
        view = self._views.get(tool)
        if view is None:
            view = self._views[tool] = _view_of(self._allowlist.entries, tool)
        return view

    def _listed(self, name: object) -> _Listed | None:
        """The tool of this session whose name is exactly `name`, if one was listed."""
        if type(name) is str and len(name) <= MAX_NAME:
            return self._tools.get(name)
        return None

    def _tick(self) -> float | None:
        try:
            return float(self._monotonic())
        except Exception:
            return None

    def _elapsed_ms(self, pending: _Pending | None) -> int | None:
        now = self._tick()
        if pending is None or pending.started is None or now is None:
            return None
        return max(0, round((now - pending.started) * 1000))

    def _door_id(self, value: object) -> object:
        if type(value) is int and 0 <= value < MAX_ID:
            return value
        try:
            canonical = json.dumps(value, sort_keys=True, ensure_ascii=True)
        except (ValueError, TypeError, RecursionError):
            return "#?"
        digest = hashlib.blake2b(canonical.encode("ascii"), digest_size=16).digest()
        number = self._id_numbers.get(digest)
        if number is None:
            if len(self._id_numbers) >= MAX_ID_NUMBERS:
                return "#?"
            number = self._id_numbers[digest] = self._next_number
            self._next_number += 1
        return f"#{number}"

    def _new_id(self) -> str:
        """A written id that no other request or response has."""
        self._next_number += 1
        return f"#{self._next_number - 1}"

    def _has_place(self, requests: _Requests) -> bool:
        """Whether an exchange may remember one more id. It always may remember one, so that no
        client can stop the pairing of the others."""
        return self._held < MAX_PENDING or not requests.ids

    def _request_id(self, side: str, raw: Any) -> object:
        """The written id of a plain request. In an exchange it is not one that waits for its
        answer elsewhere, so that who pairs by the written id pairs rightly."""
        requests = self._requests_of(side)
        if requests is None or requests.ids is None:
            return self._door_id(raw)
        known = requests.ids.get(raw)
        if known is not None:
            known.waiting += 1
            return known.text
        if self._held >= MAX_PENDING or len(self._unanswered) >= MAX_UNANSWERED:
            written: object = self._new_id()
        else:
            written = self._door_id(raw)
            if written == "#?" or written in self._unanswered:
                written = self._new_id()
            else:
                self._unanswered.add(written)
        if self._has_place(requests):
            requests.ids[raw] = _Written(written)
            self._held += 1
        return written

    def _response_id(self, requester: str | None, raw: Any) -> object:
        """The written id of a response: in an exchange that of its request, if it has one."""
        requests = self._requests_of(requester)
        ids = requests.ids if requests is not None else None
        known = ids.get(raw) if ids and id_kind(raw) is not None else None
        if ids is None or known is None:
            written = self._door_id(raw)
            return self._new_id() if written == "#?" and ids is not None else written
        known.waiting -= 1
        if known.waiting <= 0:
            del ids[raw]
            self._held -= 1
            self._unanswered.discard(known.text)
        return known.text

    def _token_key(self, key: object) -> bool:
        """True when a top-level argument key is the token parameter or looks like it. A key
        that is not exactly a str, or is not folded (see `_Folds`), is taken for a look-alike."""
        if type(key) is not str or key == self._token_param:
            return True
        return self._folds.of(key) in (None, self._token_fold)

    def _args_hash(self, arguments: object) -> str | None:
        try:
            canonical = json.dumps(
                arguments, sort_keys=True, separators=(",", ":"), ensure_ascii=True
            )
        except (ValueError, TypeError, RecursionError):
            return None
        return hmac.new(self._salt, canonical.encode("ascii"), hashlib.sha256).hexdigest()[:16]

    # Requests

    def _request(self, side: str, message: dict[Any, Any]) -> None:
        self._requests += 1
        method = _method(message["method"])
        request_id = self._request_id(side, message["id"])
        params = message.get("params")
        params = params if type(params) is dict else {}
        event: dict[str, object] = {"from": side, "method": method, "id": request_id}
        pending = _Pending(method, self._tick())
        if side == "client" and method == "tools/call":
            listed = self._listed(params.get("name"))
            tool = listed.name if listed is not None else None
            arguments = params.get("arguments", {})
            event["tool"] = tool if tool is not None else UNLISTED
            if listed is not None:
                event["class"] = listed.kind
            declared = listed.declared if listed is not None else frozenset()
            hashed = arguments
            if self._token_param is not None and type(arguments) is dict:
                hashed = {k: v for k, v in arguments.items() if not self._token_key(k)}
                declared = declared.intersection(hashed)
            event["args"] = _Walk(self._view(tool)).arguments(arguments, declared)
            digest = self._args_hash(hashed)
            if digest is not None:
                event["args_hash"] = digest
            pending.call = True
            pending.tool = tool
            name = params.get("name")
            pending.shown = tool
            if tool is None and type(name) is str and name in self._guard_names:
                # Only the name: the tool is not known, so no class, view or declared names.
                event["tool"] = pending.shown = name
            pending.called = name if _is_clean(name) else None
        elif side == "client" and method == "initialize":
            if not self._identified["client"]:
                self._identified["client"] = True
                info = params.get("clientInfo")
                info = info if type(info) is dict else {}
                event["client"] = _who(info, self._token_param is not None)
                event["protocol"] = _protocol(params.get("protocolVersion"))
            capabilities = params.get("capabilities")
            names = list(capabilities) if type(capabilities) is dict else []
            known = sorted(n for n in names if type(n) is str and n in KNOWN_CAPABILITIES)
            event["capabilities"] = known
            if len(names) > len(known):
                event["capabilities_other"] = len(names) - len(known)
        if side == "client" and method != "initialize" and not self._identified["client"]:
            raw = message.get("params")
            if type(raw) is dict:
                event.update(
                    self._carried("client", raw, CLIENT_INFO_META, "client", PROTOCOL_META)
                )
        self._track(side, message["id"], pending)
        self._write("request", event)

    def _carried(
        self,
        side: str,
        container: dict[Any, Any],
        info_key: str,
        info_field: str,
        protocol_key: str | None,
    ) -> dict[str, object]:
        """The identity fields of `side` that `container` carries in its `_meta`, if any.

        The first container that is a carrier, or is ambiguous, settles the side's identity for
        the session; an ambiguous one gives no fields.
        """
        guarded = self._token_param is not None
        found = _meta_identity(container, info_key, info_field, protocol_key, guarded, self._folds)
        if found is None:
            return {}
        self._identified[side] = True
        return {} if found is _AMBIGUOUS else found

    def _tracks(self, side: str) -> bool:
        """True when a request of `side` with an id that is not outstanding will be tracked."""
        requests = self._requests_of(side)
        if requests is None or requests.gap is not None:
            return False
        if requests.ids is not None:
            return self._has_place(requests)
        return sum(len(each.pending) for each in self._requested.values()) < MAX_PENDING

    def _track(self, side: str, raw_id: object, pending: _Pending) -> None:
        """Remember an outstanding request so its response can be paired.

        The id is canonical for `side` when its shape was decided. A request beyond MAX_PENDING
        is a gap, and so is one of another kind than the ids of `side`: an earlier item of a
        batch whose shapes were decided at the pending limit can fix the kind after that. Once a
        side has a gap nothing more is tracked for it.
        """
        requests = self._requests_of(side)
        if requests is None or requests.gap is not None:
            return
        kind = id_kind(raw_id)
        entry = requests.pending.get(raw_id)  # type: ignore[call-overload]
        # In an exchange `_request_id` has just looked whether there is room for the request.
        room = self._tracks(side) if requests.ids is None else raw_id in requests.ids
        if requests.kind not in (None, kind):
            self._stop_pairing(side, "kind")
        elif entry is not None:
            entry.outstanding += 1
            entry.ambiguous = True
        elif not room:
            self._stop_pairing(side, "limit")
        else:
            requests.kind = kind
            requests.pending[raw_id] = pending  # type: ignore[index]

    def _pair(self, requester: str | None, raw_id: object) -> tuple[_Pending | None, str]:
        """The request that a response answers, or None and why it is unpaired.

        Only while the requester's stream has no gap and exactly one request with that id is
        outstanding from it.
        """
        requests = self._requests_of(requester)
        if requests is None:
            return None, "unknown"
        if requests.gap is not None:
            return None, "gap"
        if id_kind(raw_id) is None:
            return None, "unknown"
        entry = requests.pending.get(raw_id)  # type: ignore[call-overload]
        if entry is None:
            return None, "unknown"
        entry.outstanding -= 1
        if entry.outstanding <= 0:
            del requests.pending[raw_id]  # type: ignore[arg-type]
        return (None, "ambiguous") if entry.ambiguous else (entry, "")

    # Responses

    def _response(self, side: str, message: dict[Any, Any]) -> None:
        self._responses += 1
        requester = "client" if side == _PROXY else _SIDES.get(side)
        response_id = self._response_id(requester, message["id"])
        pending, why = self._pair(requester, message["id"])
        error = message.get("error")
        result = message.get("result")
        if (
            pending is not None
            and type(result) is dict
            and _result_lookalike(pending.method, result, self._folds)
        ):
            pending, why = None, "ambiguous"
        call = pending is not None and pending.call
        tool = pending.tool if pending is not None else None
        shown = pending.shown if pending is not None else None
        failed_result = call and type(result) is dict and result.get("isError") is True
        ok = error is None and not failed_result
        event: dict[str, object] = {"from": side, "id": response_id}
        if pending is None:
            event["unpaired"] = why
        else:
            event["method"] = pending.method
        if call:
            event["tool"] = shown if shown is not None else UNLISTED
        event["ok"] = ok
        event["bytes"] = _encoded_size(error if error is not None else result)
        elapsed = self._elapsed_ms(pending)
        if elapsed is not None:
            event["ms"] = elapsed
        # Nothing of a line the proxy wrote itself passes the allowlist: it can hold a token.
        kept = pending is not None and side != _PROXY
        walk = _Walk(self._view(tool) if kept else _NO_VIEW)
        if not ok:
            written = self._error_event(walk, error)
            if call and side != _PROXY:
                written.update(self._facts(pending, error, result))
            event["error"] = written
        if call and type(result) is dict:
            event["content"], more = _content_summary(result)
            if more:
                event["content_more"] = more
            structured = result.get("structuredContent")
            if type(structured) is dict:
                event["result"] = walk.value(structured, (_RESULT,), 0)
        if pending is not None and side == "server" and not self._identified["server"]:
            if pending.method == "initialize":
                if type(result) is dict:
                    self._identified["server"] = True
                    info = result.get("serverInfo")
                    info = info if type(info) is dict else {}
                    event["server"] = _who(info, self._token_param is not None)
                    event["protocol"] = _protocol(result.get("protocolVersion"))
            elif type(result) is dict:
                event.update(self._carried("server", result, SERVER_INFO_META, "server", None))
        self._write("response", event)
        if pending is not None and pending.method == "tools/list" and side == "server" and ok:
            self._tools_event(result)

    @staticmethod
    def _error_event(walk: _Walk, error: object) -> dict[str, object]:
        if type(error) is dict:
            message = walk.value(error.get("message"), (_ERROR, "message"), 0)
            return {"code": _error_code(error.get("code")), "message": message}
        return {"code": None, "message": _marker(error)}

    def _facts(self, pending: _Pending, error: object, result: object) -> dict[str, object]:
        """The facts about the text of the answer to a failed call; none when they cannot be had,
        so that a fault here costs neither the event nor the pairing."""
        listed = None if pending.tool is None else self._tools.get(pending.tool)
        try:
            return _text_facts(
                error, result, self._tool_names, self._tools_whole, pending.called, listed
            )
        except Exception:
            return {}

    # Tool lists

    def _tools_event(self, result: object) -> None:
        listed = result.get("tools") if type(result) is dict else None
        if type(listed) is not list:
            return
        tools: list[dict[str, object]] = []
        params: dict[str, list[str]] = {}
        params_unclean: dict[str, int] = {}
        unclean = max(0, len(listed) - MAX_TOOLS)
        for raw in listed[:MAX_TOOLS]:
            name = raw.get("name") if type(raw) is dict else None
            if not _is_clean(name):
                unclean += 1
                continue
            try:
                tool = Tool.model_validate(raw)
            except ValueError:
                unclean += 1
                continue
            declared, dropped, whole = _declared_properties(tool.input_schema)
            kind = tool_class(name, tool.description[:1000], tool.annotations)
            tools.append({"name": name, "class": kind})
            params[name] = declared
            if dropped:
                params_unclean[name] = dropped
            if name in self._tools or len(self._tools) < MAX_TOOLS:
                self._tools[name] = _Listed(name, frozenset(declared), kind, whole)
                self._tool_names.add(name)
            else:
                self._tools_whole = False
        if unclean:
            self._tools_whole = False
        self._write("tools", _fit_tools(tools, params, params_unclean, unclean))
