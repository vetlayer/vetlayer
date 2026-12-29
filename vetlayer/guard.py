"""The guard: what one client line may do while guarded tools are configured.

The invariant. While the guard is on, a `tools/call` for a guarded tool reaches the upstream
only when this session was given a proposal for that tool with those arguments and the call
carries that proposal's token, unused and not expired. When the guard cannot tell, it does not
forward.

The guard is given one client line at a time, as `parse_message` read it, and answers with a
`Decision`: forward the line as the bytes the client sent, forward a rewritten call instead,
answer the client, or drop the line. It has no I/O, no logging, no clock of its own, no
threads and no environment, and it knows nothing about a transport. One `Guard` belongs to one
session and to one caller: it is not thread-safe.

The guard fails closed. A line it cannot decide is not forwarded, and an exception anywhere in
it is a refusal (`internal`), never a forward. No part of an exception is written anywhere.
"An exception" is an `Exception`: `decide` and `decide_line` raise none. A `BaseException`
that is not one (a `KeyboardInterrupt` or a `SystemExit` out of the clock or the token
factory) is not caught and leaves the guard; the caller that lets it pass must not forward the
line.

What the guard is given is checked like what a client sends. A line that is not exactly
`bytes`, and a line cap that is not exactly an int of 0 or more, give the `internal` drop. A
clock that does not return a finite int or float, and a token factory that does not return a
str of 1 to 256 of `[A-Za-z0-9_-]` that is neither outstanding nor remembered as spent, give
the `internal` refusal of the call that needed them.

The decision
============

The decision is a relay behind a list of checks, the methods named `_check_*`. Each check
refuses one thing and passes whatever it is not about, and a call is forwarded only when every
check on its way passed. Three checks come after others that name a cause of their own, and
refuse some of the lines those refuse. `_check_message` refuses, as `not_a_message`: all that
`_check_ambiguous_line` refuses, since no such value is exactly a dict or a list; of what
`_check_batch` refuses, an element at the top of a batch that is not exactly a dict (a batch
inside a batch, a list that holds itself, a value of a type JSON does not have) and a `method`
that is not exactly a str; of what `_check_lookalike_method` refuses, a `method` that is not
exactly a str; and of what `_check_lookalike_message_key` and `_check_unsafe_keys` refuse, a
dict with no `method` that is not an answer. `_check_version` refuses, as `jsonrpc_version`, a
message whose `jsonrpc` is not exactly "2.0": so, of what `_check_lookalike_message_key` and
`_check_batch` refuse, a look-alike of `jsonrpc` at the top of a message without `jsonrpc`, and
of what `_check_unsafe_keys` refuses, a key that changes objects inside the value of `jsonrpc`;
and of what `_check_message` refuses, all of it but a dict with `jsonrpc` exactly "2.0" at its
top and a batch of which every element at the top is such a dict, the empty batch included: so a
value at the top that is neither a dict nor a list, a dict without that `jsonrpc` that is no
message, and a batch with an element at its top that is not such a dict, such as `[5]` or a
batch inside a batch. `_check_message_keys` refuses, as `extra_key`, a message with a key at its
top that does not belong to its kind: so, with `_check_message`, all that
`_check_lookalike_message_key` refuses; of what `_check_unsafe_keys`, `_check_fold_cap` and
`_check_plain` refuse, a key at the top of a message that changes objects, is too long or is
outside printable ASCII; of what `_check_batch` refuses, an element with a look-alike key at its
top; and of what `_check_message` refuses, a dict with no `method` and a key that an answer does
not have, such as `params`. None of the three refuses a `method` that is a str, or anything
below the top but the value of `jsonrpc`, so a look-alike method such as `Tools/Call`, a call at
the top of a batch, a key that changes objects inside `params`, and a `method` that is too long
or outside printable ASCII are stopped by their own check alone. A fourth, `_check_readable_id`
(row 12a), refuses as `call_id_range` all that `_check_call_id` refuses of a call that names a
guarded tool exactly, when no check between them refuses it first, since an id that is neither
exactly a str nor exactly an int is no id that pairing accepts; such a line is dropped, because
only an id that is exactly a str or an int is written back. A call of any other tool with such
an id is stopped by `_check_call_id` alone. One check, `_check_single_use`, refuses nothing
itself: it is the step that spends a presented token. No flag, option or setting turns a check
off. The rows, in order:

0. Everything runs inside one `try`. An exception gives the `internal` refusal.
1. A line no strict reader read (`AMBIGUOUS`, `OVERSIZE`, or a value of a type JSON does not
   have) is dropped, cause `unreadable`. No id is read out of such a line, and no token.
   `BLANK` is forwarded.
2. A value at the top that is neither a dict nor a list (a JSON string, number, bool or null)
   is refused, cause `not_a_message`; it has no id, so the line is dropped. A JSON string is
   not read a second time.
3. A batch (a `list`): first the spending step of row 4 runs for every element at the top of the
   batch. Then the batch is dropped, in this order: cause `unsafe_key` when it has a key that
   changes objects (see "Clear messages" below) at any depth; cause `unreadable` when any
   element, at any depth of nested lists, is a dict with a look-alike of a top-level key or a
   `method` that is or looks like `tools/call`, or a dict whose `method` is of a type JSON does
   not have, or is a value no parser produces (a type JSON does not have, a list met twice);
   cause `not_a_message` when it is empty or any element at its top is not a message (see
   `is_message`); cause `jsonrpc_version` when an element at its top does not have `jsonrpc`
   exactly "2.0" (see `is_version_2`); cause `extra_key` when an element at its top has a key
   that does not belong to its kind (see "Clear messages" below). Any other batch, one of
   requests without `tools/call`, notifications and answers, is forwarded. A batch is never
   answered and never rewritten.
4. The spending step. A token is spent by any message that presents it, whatever the message
   is and whatever becomes of it: accepted, refused, dropped or forwarded. Only a fault of the
   guard itself, before this row or in it, can leave one unspent (see below). A message presents
   a token when it is exactly a dict and the token stands in it under `params`, then
   `arguments`, then the token parameter, each of the three spelled exactly or as a
   look-alike, the first two being exactly dicts and the token exactly a str. Every
   outstanding proposal whose token is presented is spent now, before anything else is
   decided. So a token is spent by a call of a tool that is not guarded (the call is then
   forwarded with a token that is dead), by a call with a look-alike name, method or key, by a
   message of another method, and by a message at the top of a batch. A token anywhere else
   in a message is not presented: deeper inside an argument, outside `arguments`, in a batch
   inside a batch, under a key that changes objects, in a JSON string. A line refused for its
   form or for such a key (rows 2, 3, 5 and 6) is never forwarded, so no server reads a token
   that stands elsewhere in it, and that token stays outstanding.
5. A dict with a key that changes objects at any depth (see "Clear messages" below) is
   refused, cause `unsafe_key`. A dict with a top-level key that looks like `jsonrpc`, `id`,
   `method` or `params` without being it is refused, cause `lookalike`.
6. A `method` that looks like `tools/call` without being it is refused, cause `lookalike`, and
   so is a `method` of a type JSON does not have. A method is compared as a tool name is, the
   underscore folded away too (see "Looks like" below). A dict that is not a message (see
   `is_message`) is refused, cause `not_a_message`: a `method` that is not a str, or no `method`
   and not an answer. A message whose `jsonrpc` is not exactly the str "2.0" is refused, cause
   `jsonrpc_version`. A message with a key at its top that does not belong to its kind is
   refused, cause `extra_key`: a request or a notification has only `jsonrpc`, `id`, `method`
   and `params`, an answer only `jsonrpc`, `id`, `result` and `error`. A message with a `method`
   other than `tools/call`, and an answer, are forwarded: the guard decides the calls of
   `tools/call`, and every other request, every notification and every answer passes.
7. A `tools/call` without an `id` that is exactly a str or exactly an int is refused, cause
   `call_id`, whatever tool it names, before the checks of `params` in this row and after it (see
   "Clear messages" below). Such a call has no id that is written back, so the line is dropped. Then
   a `tools/call` is refused, cause `unreadable`, unless `params` is exactly a dict, `name` exactly
   a str and `arguments` exactly a dict or absent; and refused, cause `lookalike`, when `params` has
   a key that looks like `name` or `arguments` without being it. The look-alike is named before a
   `name` that is missing or of another type. Absent arguments are `{}`.
8. A `name` that is not exactly a guarded one is refused, cause `lookalike`, when it has a
   character outside printable ASCII or looks like a guarded one. A tool name is compared more
   widely than a key (see "Tool names" below). A name that is exactly a guarded one is matched
   before anything is folded, so two guarded names that look like each other are two tools and
   both work.
9. A call that names a guarded tool exactly is refused, cause `unreadable`, when a value
   anywhere in the message, at any depth, is not exactly a dict with keys that are exactly
   str, a list, a str, an int, a float, a bool or None, or when a dict or list is met twice.
   No parser produces either, and the guard reads a guarded call three times (to show it, to
   bind it and to write it), so each read must give the same.
10. A call, guarded or not, with an argument that looks like the token parameter without
    being it is refused, cause `lookalike`. A call of a tool that is not guarded may carry the
    token parameter itself.
11. A call of a tool that is not guarded is refused, cause `cap`, when the session has
    forwarded `max_calls` calls; otherwise it is counted and forwarded as the bytes the client
    sent. Its id, a str or an int by row 7, need not be one that pairing accepts.
12. A call that names a guarded tool exactly:

    a. No readable id (`vetlayer.record.id_kind`): refused, cause `call_id_range`. Row 7 has
       refused a call with no id, or with one that is neither a str nor an int, so this is an
       int below 0 or of 2**31 or more, or a str that pairing does not accept. The refusal is
       answered as every refusal is: with the tool result of a refused `tools/call` and the id
       written back exactly, so the client does not wait, or dropped when the id cannot be
       written back within the bound (see "Answers" below). Either way nothing is held,
       forwarded or counted toward the cap, and no token is made.
    b. The cap is reached: `cap`.
    c. The tool was marked with `mark_token_param_taken`: `token_param_taken`.
    d. No token parameter among the arguments: the call is held. The guard makes a token,
       keeps it with the tool, the digest of what it is bound to and the time, and answers
       the client with the proposal and the token. At most 32 proposals are outstanding; the
       oldest goes, and its token is then unknown, not used. A held call does not count
       toward the cap. A hold that fails on the way (the clock, the token, the proposal)
       leaves no proposal behind.
    e. The value of the token parameter is not the token of a proposal that was outstanding
       when the call arrived: `used` when it is a str whose SHA-256 is in the memory of spent
       tokens, else `unknown_token`.
    f. The proposal was made for another tool: `other_tool`.
    g. The proposal was made for other arguments, or for other keys of `params` beside them
       (see "The binding"): `other_arguments`.
    h. The proposal is `expires_s` old or older on the clock: `expired`.
    i. Otherwise the call is confirmed: it is counted and forwarded, rewritten.

    A token the call presents was spent by row 4 before this row began, so every refusal
    in it, and a fault in it, costs the token.

What is not spent. First, a token in a line no strict reader read (row 1), because nothing is
read out of such a line. Second, a token the guard had not come to when it failed (row 0). Row
4 reads the tokens of a message one after another, so a fault before row 4 leaves every token
of the message outstanding, and a fault in row 4 leaves those it had not come to, in a batch
those of the later elements too. Spending a token is two steps: its proposal leaves the
outstanding ones, then the digest of the token joins the memory of spent tokens. After a fault
between the two the token confirms nothing, and a later call that presents it reads
`unknown_token`, not `used`. The message the guard failed on gets the `internal` refusal and
is not forwarded, and a token that was left outstanding confirms what it always could: the
call it was issued for, once.

Tool names. A tool whose name has a character outside printable ASCII cannot be called while the
guard is on, unless it is guarded by exactly that name. Printable ASCII is U+0020 to U+007E, so a
control character is outside it, U+0000 and U+007F included. The reason is that a server may drop
or replace such a character before it matches the name, or stop reading at it, and which ones
depends on the server: the guard would let pass another name and the server would run the guarded
tool.

A name in printable ASCII is compared more widely than a key: in row 8 the underscore folds away
too, so names that differ only by underscores, hyphens, dashes or spaces look alike. With
`delete_ticket` guarded, `deleteticket`, `delete-ticket`, `deleteTicket` and `delete__ticket`
are look-alikes of it. The reason is that a server may match names loosely: one that takes
`delete-ticket` for `delete_ticket` would run the guarded tool for a name the guard let pass.
The cost is that an unguarded tool whose name differs from a guarded one only that way cannot be
called while the guard is on, however exactly a client spells it. So it is with one of `c++_run`
and `c#_run` when the other is guarded, and with `cafe_run` when `caf\u00e9_run` is. It can be
called again only when it is on the list of guarded tools itself, where its name is matched
exactly and its calls are held. A guarded name with no letter and no digit, such as `___`, folds
to nothing: its look-alikes are the names that fold to nothing as well, and no other name is one.

"Looks like" is `fold_shown`, the one fold of the guard, for the method, the keys, the token
parameter and the tool names. It folds a name one character at a time: the character is taken
apart into its letters and marks (NFKD), the marks and the characters for which
`cannot_be_shown` is true are dropped, and what is left goes through the recorder's fold,
`vetlayer.record.fold`, in which case, white space, symbols and punctuation other than the
underscore fold away. The Greek iota folds away with the marks: one of them, the iota subscript, is
an iota to a server that changes case first and nothing to one that drops marks first. Keys and
the token parameter keep the underscore. The method is folded as a tool name is, the underscore
away too (`_fold_name`), because a server may build the name of a handler from the method and
write `/` as `_` or `__`: with the guard on, `tools_call`, `tools__call`, `_tools/call` and
`tools/call_` are look-alikes of `tools/call`. No other method of MCP folds to it.

What characters outside ASCII fold to matters for the two names that may hold them: a guarded name
and an argument name. The fold of a name is the folds of its characters, one after another, so a
server may compose or take apart (NFC, NFD, NFKC, NFKD), change case and drop marks and characters
nobody sees, each as often as it likes and in any order: an argument name it then reads as the
token parameter is that name or a look-alike of it, and so is a tool name it then reads as a
guarded one.

An argument name, or a name in printable ASCII, of nothing but characters that fold away folds to
nothing and looks like none of the names of rows 5, 6, 7 and 10. In rows 5, 7 and 10 a key that is
not exactly a str is taken for a look-alike. Every value read from a message is judged by its exact
type, never as an instance of a subclass.

Three kinds of string are not folded. Each is taken for a look-alike of whatever it is compared
with, after an exact match is decided:

- A tool name, a `method`, a top-level key or a key of `params` with a character outside printable
  ASCII (`_check_plain`). MCP has no such method and no such key, and a server that reads
  `tools/call` in a longer `method` runs the same tool as one that reads a guarded name in a longer
  name.
- A string of more than `MAX_FOLDED` (256) characters (`_check_fold_cap`), so that no name costs
  more than a short one. The guard's own names and the token parameter are shorter.
- An argument name, a property of a tool or a name of the config with a character that this
  Python's Unicode data does not know, category `Cn` (`_check_fold_known`). In a later version of
  Unicode it may be another form of a letter, as U+1CCD9 is of `D`, and a server with that version
  may read it so. The noncharacters are in the same category and are treated the same. A character
  for private use is not: no version of Unicode gives it another form, so it folds away like any
  character nobody sees.

So a message with a top-level key or a `method` like that is refused, cause `lookalike` (in a batch:
the batch is dropped), and so is a `tools/call` with such a key of `params`, tool name or argument
name. In row 4 such a key counts as a look-alike of `params`, of `arguments` and of the token
parameter, so a token that stands under it is spent. The cost of the first kind is that a message of
any method, a response included, with a top-level key outside printable ASCII is refused, or dropped
when it has no `method` that is a str or no id that is written back, or stands in a batch.

Clear messages
==============

A server may read a line differently from the guard, and see a call where the guard saw none. So
the guard passes on only what is clearly a message, nothing with a key that changes objects, no
message without `"jsonrpc": "2.0"`, no message with a key at its top beside those of a JSON-RPC
message, and no tool call without an id that is a string or a whole number.

A message is a request or a notification, with a `method` that is exactly a str, or an answer,
with no `method`, an `id` (null too) and exactly one of `result` and `error` (`is_message`).
Anything else is refused, cause `not_a_message`: a `method` that is a list, a dict, a number, a
bool or null, which a server may still use to find a handler (in JavaScript `handlers[["tools/
call"]]` is the handler of `tools/call`); an object with neither a `method` nor the form of an
answer; and a line that is a JSON string, number, bool or null, which a server that decodes a
string a second time may read as a call. A batch that is empty, or that holds an element that is
not a message, is refused the same way.

A key that changes objects is one that some servers read not as a name but as a change to the
object it is in (`changes_objects`): `__proto__` (a JavaScript object's prototype, where a
`method` can hide from the guard and still be found by the server), `<<` (a YAML merge key),
`json_class` (an object of that class, to some Ruby readers), and `constructor` holding an object
with `prototype` in it. Such a key at any depth of objects and lists, in a request, a
notification, an answer or a batch, is refused, cause `unsafe_key`. A key that only holds one of
these names as a part, such as `x__proto__`, a key in another case, and a value that is one of
them, are names like any other.

A message has `jsonrpc` exactly "2.0" (`is_version_2`), as MCP requires of every message and as
the MCP SDK writes on every one: not the number 2 or 2.0, not "2" or "2.0 ", not null, not a
subclass of str, and not absent. A message, or an element at the top of a batch, without it is
refused, cause `jsonrpc_version`. A server or a recorder that reads only messages with "2.0"
would otherwise see no message where the guard passed one on, and a value of another type there
could hold anything, a target of a reference included.

A message has only the keys of its kind (`only_message_keys`): a request or a notification, which
has a `method` key, has only `jsonrpc`, `id`, `method` and `params`; an answer only `jsonrpc`,
`id`, `result` and `error`. A message, or an element at the top of a batch, with any other key at
its top is refused, cause `extra_key`, so nothing stands at the top of a message beside the keys
of its kind. No message of the MCP SDK has another key there. A `tools/call` that also carries
`result` or `error` is refused so: one SDK reads `tools/call` with `error` as an answer and with
`result` as a request, so the guard cannot tell what a server makes of it. The keys are compared
exactly: a look-alike of `jsonrpc`, `id`, `method` or `params` is refused before, cause
`lookalike`, and a key that the look-alike check does not fold to one of them, such as
`json_rpc`, `Result` or `_meta`, is an extra key.

A tool call has an id. MCP requires of every request an id that is a string or an integer, never
null, and a `tools/call` without an id is a notification, which no server answers and which the
recorder pairs with nothing. So a `tools/call` needs an id that is exactly a str or exactly an int
(`_check_call_id`): one with no `id`, or with an id that is null, a bool, a float (`1.0` and
`1e3` too), a list or an object, is refused, cause `call_id`, whether its tool is guarded or not.
Any str and any int pass this check, however long or large: an int below 0 or of 2**31 or more
and the empty string are within JSON-RPC, and a call of a tool that is not guarded with such an id
is forwarded. A guarded call needs more, an id that pairing accepts (row 12a). A call refused
with cause `call_id` has no id to write back, so it is never answered: the line is dropped. A
guarded call refused with cause `call_id_range` has an id that is exactly a str or an int, and
is answered with that id when it is within the bound, as every refusal is (see "Answers" below).

A refusal for a key that changes objects, for `jsonrpc` or for an extra key is answered, as any
refusal is, when the message has an id that is written back and a `method` that is a str (see
"Answers" below). A refusal for the form is never answered, because a message with a `method` that
is a str is clear. So each of the five lines a server may read as a call without being asked (a call
under `__proto__`, under `constructor.prototype`, in a JSON string, under a `method` that is a list,
and an object with an id and no other part of a message) is dropped.

What bounds the time of a decision is the length of the line: the work grows in proportion to
it, and `decide_line` is given a cap. The slowest line of 16 MiB that was measured, with argument
names that run through all of Unicode, took about ten seconds of CPU. A caller that serves one
session holds up only the client that sent the line; one that serves several sessions on one event
loop holds up all of them for that time.

Answers. A refusal of the guard, whatever its cause, is answered when the message is exactly a
dict that a strict reader read, its `id` is exactly an int or exactly a str within the bound,
and its `method` is exactly a str (`_answered_id`). Within the bound is an int whose JSON has at
most `MAX_ANSWERED_ID` characters, or a str that is strict UTF-8, with no lone surrogate, whose
JSON as `serialize` writes it has at most `MAX_ANSWERED_ID` characters; every id that pairing
accepts is within it. The id is written back exactly as the client sent it, of the same type and
value, so the client does not wait. Everything else is dropped and counted in `Guard.dropped`,
with the same cause: a line no strict reader read, a batch, a message whose `method` is not
exactly a str (so every `not_a_message` and every answer), and a message with no `id`, with an
id of another type, or with one past the bound. The answer is a JSON-RPC response with the
request's id, in the form the client expects for the `method` it sent, whatever the cause,
`internal` included.

A held call, and a refused message whose `method` is exactly `tools/call`, get a tool result:
one text block and `isError` true, because nothing was done, and because a client that checks a
successful result against the tool's output schema skips that check for an error result. The
result ends with `"resultType": "complete"`, because from protocol version 2026-07-28 on MCP
requires that key of every result and a client rejects a result without it, while a client of
an earlier version ignores the key.

Any other request that is refused gets a JSON-RPC error: `{"jsonrpc": "2.0", "id": ID, "error":
{"code": -32600, "message": SENTENCE}}`, with no `data`. -32600 is JSON-RPC's "Invalid Request".
A tool result is not a result of another method: a client fails on it without the reason, or
takes it for the success of a `ping`. A `method` that only looks like `tools/call` is another
method here.

The text of a refusal, in either form, is one fixed entry of `REFUSALS`; it says what to do next
and never repeats anything the client sent.

Tokens
======

A token comes from `secrets.token_urlsafe(32)` unless the caller passes its own factory. The guard
keeps it in memory only and gives it out in the held answer alone, never in a repr, an exception or
a refusal. A client can repeat it anywhere in a message, where it is text like any other to the
recorder; `vetlayer.record` says which text is written. A presented value is compared with every
outstanding token with `hmac.compare_digest`. The memory of spent tokens holds their SHA-256
digests, never the tokens, at most 256, oldest out; a token that left it, was pushed out while
outstanding, or was never issued is `unknown_token`.

A token works once. It is spent by the first message that presents it (row 4), not by the
call it confirms, so no message that the guard decided without a fault of its own leaves a
token it presented outstanding for a second presentation.

A proposal also ends without a message of the client that presents its token, by two methods for a
caller that serves many clients. `decline` spends the token of a proposal the person said no to, so
it is `used` afterward. `drop_expired` forgets the proposals that are too old, and their tokens are
`unknown_token` afterward, not `expired`. Neither forwards anything. They run outside the `try` of
row 0: `drop_expired` raises when the clock raises or does not return a finite number, and then the
proposals it had not come to are still outstanding.

The binding
===========

A token is bound to the tool name, exactly as configured, and to the SHA-256 of the canonical
JSON of two things: the arguments without the token parameter, and every key of `params` with
its value, except `name`, `arguments` and `_meta`. The canonical JSON is `json.dumps({"arguments":
..., "params": ...}, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
allow_nan=False)`. It is computed when the call is held and again when it is confirmed, and a
confirmation that differs in either part is `other_arguments`.

So what a client sends beside the arguments (`task`, `inputResponses`, `requestState`, a key
the protocol does not know) cannot be added, dropped or changed between the proposal and the
confirmation. `parse_message` has already refused repeated keys, numbers JSON cannot say and
lone surrogates, so the value is what a strict reader sees. The order of keys is not part of
what is bound. `1` and `1.0` are different values, and so are `true` and `1`.

Not bound: `_meta`, because a progress token differs from request to request, and the id. Those
ride along on the confirmed call as the client sent them. `jsonrpc` is not bound either, but
every message the guard passes on has `jsonrpc` exactly "2.0", so a confirmation cannot differ
from the held call there, and the rewritten line carries "2.0". A request has no other key at
its top (row 6).

The forwarded line
==================

A confirmed call is forwarded as the client's own parsed message with two changes inside
`params.arguments`: the token parameter is removed; and when the config names an idempotency
parameter for the tool and the arguments have no key of that name, that key is added last with
the first 32 hex characters of the SHA-256 of the token (UTF-8). A value the client sent for it
is left alone; it is an argument like any other and so part of the digest. Every other key of
the message and of `params` is kept, in the client's order, and `arguments` is present even
when it is then empty. The client's message is not changed; the rewritten one is made of new
dicts, and shares its nested values with the client's.

The bytes are `serialize(message)`: `json.dumps(message, ensure_ascii=True, separators=(",",
":"), allow_nan=False).encode("ascii") + b"\\n"`. One line of printable ASCII, keys in the order
held, no white space between tokens, every other character as a `\\uXXXX` escape. The guard
serializes once and hands the bytes over as `Decision.line`; the caller writes those bytes and
does not serialize again. What the upstream receives is made from the same parsed values the
digest covers, so a number is written as Python writes the parsed value (`1.10` arrives as
`1.1`).

The rewritten line can be over the cap. The cap of `decide_line` is on the line the client
sent; a character outside ASCII takes 2 to 4 bytes there and 6 or 12 as an escape, and the
idempotency value adds its own, so a line that was within the cap can come out several times
as long. A caller whose upstream has a limit of its own measures `Decision.line`.

The held answer and the proposal
================================

The text of a held answer says, in this order: that nothing was done; the proposal; the token;
how many seconds it lasts; and what to do next (show the proposal to the user, then send the
same call again with the token added as the token parameter, which is named). "The same call"
is what the token is bound to: the tool, the arguments and whatever else the call carries in
`params`, `_meta` aside.
Every line of the proposal is indented, so no client text starts a line at the margin, where
the guard's own lines are.

A proposal shows every value its token binds or says how much it left out. What is bound is the
tool, the arguments, and what the call carries in `params` beside them (see "The binding"). See
`proposal` for how a person is shown it: client text is cut and cleaned first, a name is a JSON
string wherever it stands, what is left out is counted, and no text is ever evaluated.

What the guard does not do
==========================

- It cannot make an agent ask its user. A client can confirm by itself; what the guard gives is
  two calls, a proposal to show, and a token that ties them.
- It guards names. A tool that is not on the list passes, whatever it does.
- It decides the calls of `tools/call` alone. Every other request, every notification and every
  answer is relayed, when it is clearly a message, has no key that changes objects, has `jsonrpc`
  exactly "2.0" and has no key at its top that does not belong to its kind.
- It reads a line as `parse_message` does and takes a look-alike to be what `fold_shown` says. An
  upstream that splits lines at other characters than CR and LF, or that matches names more
  loosely than row 8 does, reads lines the guard did not: with `delete_ticket` guarded,
  `delete_tickets` and `ticket_delete` are names of other tools.
- It does not follow a server that decodes percent signs or paths in a name or in the method:
  `delete%5Fticket` and `x/../delete_ticket` are names of other tools to the guard, and
  `tools%2Fcall`, `tools/call?x=1`, `tools/call#a`, `tools/call;v=1` and `tools/call/1` are
  other methods.
- A guarded name that is itself outside printable ASCII, on a server that drops or replaces such
  characters, can be reached by what is left of the name: `caf_run` or `caf?_run` when
  `caf\u00e9_run` is guarded.
- An argument name may be in any script, and one that only a server which drops letters, or a
  person who goes by their shape, reads as the token parameter is another name to the guard. It is
  bound and shown like any argument, and a token under it is neither a confirmation nor spent.
- It does not bind or show `_meta` or the id; a confirmation may differ from the held call in
  those. A request has no other key at its top, and its `jsonrpc` is "2.0".
- It does not follow references (`$ref` and `$id`, and the like). A part it does not bind
  (`_meta`) can hold the target of a reference that the arguments point to, for a server that
  follows them.
- It does not know how a server reads numbers. A proposal shows a whole number with the digits the
  client sent (`-0` as `0`), and the confirmed call carries the digits shown. A server that reads
  numbers as doubles, as any in JavaScript does by default, may act on a neighbor of a whole number
  beyond 2**53 - 1: it reads 9007199254740993 as 9007199254740992. A number with a fraction or an
  exponent is a double to the guard already: the proposal and the confirmed call both have that
  double, the same digits in both, which need not be those the client sent.
- It does not reorder text for display. A strong right-to-left letter in a value is kept, and a
  display that orders text by direction can show the digits and punctuation beside it in
  another order than the value has.
- It does not hold the rewritten line to the cap of the line the client sent.
- It does not check a config that came from a file; `GuardConfig` refuses only what would make
  the guard unsound.
"""

import functools
import hashlib
import hmac
import json
import math
import re
import secrets
import unicodedata
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Final

from vetlayer.record import AMBIGUOUS, BLANK, fold, id_kind, parse_message

__all__ = [
    "CAUSES",
    "KINDS",
    "MAX_ANSWERED_ID",
    "OVERSIZE",
    "REFUSALS",
    "Decision",
    "FirstToolList",
    "Guard",
    "GuardConfig",
    "cannot_be_shown",
    "changes_objects",
    "fold_shown",
    "is_message",
    "is_template",
    "is_version_2",
    "looks_like",
    "names_token_param",
    "only_message_keys",
    "proposal",
    "serialize",
]

KINDS = ("forward", "rewrite", "answer", "drop")
CAUSES = (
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
)
REFUSALS: Mapping[str, str] = MappingProxyType(
    {
        "expired": (
            "Nothing was done. The confirmation token is too old and is now spent. "
            "Call the tool again without a token to get a new proposal."
        ),
        "used": (
            "Nothing was done. The confirmation token was already spent: a token works once, "
            "and any request that carries it spends it, also one that is refused. "
            "Call the tool again without a token to get a new proposal."
        ),
        "unknown_token": (
            "Nothing was done. VetLayer has no proposal for this confirmation token. "
            "Call the tool again without a token to get a proposal and its token."
        ),
        "other_tool": (
            "Nothing was done. The confirmation token was given for another tool and is now "
            "spent. Call this tool again without a token to get a proposal for it."
        ),
        "other_arguments": (
            "Nothing was done. The call is not the one the confirmation token was given for: "
            "its arguments, or something else it carries in params, differ, and the token is "
            "now spent. Call the tool again without a token to get a proposal for this call, "
            "then confirm with exactly the same call and the token."
        ),
        "lookalike": (
            "Nothing was done. A key, the method or the tool name in this request looks like "
            "another one without being it, or cannot be compared safely. Send the request again "
            "with every key and name spelled exactly. If they already are, this request cannot "
            "be made here: a name in it is too close to that of a guarded tool or to a name "
            "VetLayer uses, is longer than 256 characters, or has a character that servers do "
            "not all read in the same way, which for any name but that of an argument is any "
            "character outside printable ASCII. A tool with such a name can be called only when "
            "it is on the list of guarded tools by exactly that name, and that list takes no "
            "name of more than 200 characters, with white space at either end, or with a "
            "control or invisible character. An argument whose name is too close to that of the "
            "token parameter can be sent only when the guard settings give the token parameter "
            "another name. Tell the user, and do not try again."
        ),
        "unreadable": (
            "Nothing was done. VetLayer could not read this request as one tool call. "
            "Send it again with params as an object, name as a string and arguments as an object."
        ),
        "not_a_message": (
            "Nothing was done. VetLayer passes on only what is clearly a request or a "
            "notification, which has a method that is a string, or an answer, which has an id "
            "and either a result or an error. Send the message again in that form."
        ),
        "unsafe_key": (
            "Nothing was done. This message has a key that some servers do not read as a name "
            "but as a change to the object it is in: __proto__, <<, json_class, or constructor "
            "with a prototype in it. Send it without that key."
        ),
        "extra_key": (
            "Nothing was done. This message has a key at its top that does not belong there. "
            "VetLayer passes on only jsonrpc, id, method and params on a request or a "
            "notification, and only jsonrpc, id, result and error on an answer. Send it without "
            "that key."
        ),
        "jsonrpc_version": (
            'Nothing was done. VetLayer passes on only messages that have "jsonrpc": "2.0" at '
            "their top. Send the message again with it."
        ),
        "call_id": (
            "Nothing was done. A tool call needs an id that is a string or a whole number, and "
            "this one has none. VetLayer does not pass on such a call. Send it again with an id."
        ),
        "call_id_range": (
            "Nothing was done. VetLayer holds or passes on a call of this tool only when its id is "
            "a whole number from 0 to 2147483647, or a string of 1 to 128 printable ASCII "
            "characters (U+0020 to U+007E) that does not start or end with a space. A "
            "confirmation token sent with this call may now be spent: do not send it again. "
            "Send the call again with such an id and without a token."
        ),
        "cap": (
            "Nothing was done. This session has reached its limit of tool calls, so no more tool "
            "calls will run in it. Tell the user that the limit was reached."
        ),
        "token_param_taken": (
            "Nothing was done. VetLayer cannot tell a parameter of this tool from the "
            "confirmation token, so the calls of the tool cannot be confirmed. The name of the "
            "parameter is the same or similar, is longer than 256 characters, or has a "
            "character VetLayer does not know. Tell the user that another name for the token "
            "parameter in the guard settings helps only when the two names are the same or "
            "similar."
        ),
        "internal": (
            "Nothing was done. VetLayer could not check this request because of a fault of its "
            "own. Tell the user, and do not count on a second try to work."
        ),
    }
)

MIN_EXPIRES_S = 30
MAX_EXPIRES_S = 3600
MAX_OUTSTANDING = 32
MAX_SPENT = 256
MAX_VALUE_CHARS = 200
MAX_PROPOSAL_CHARS = 4000
MAX_TEMPLATE_CHARS = 3000
MAX_BESIDE_CHARS = 1000
# What a rendered template leaves free of the proposal beside the part for what a call carries
# beside its arguments: enough for the note of its cut, the heading of the arguments it does
# not show, the line that counts them and the note on replaced characters, which are fewer than
# 140 characters and the digits of two numbers.
MAX_FIXED_CHARS = 200
MAX_FOLDED = 256
# The most characters the id of a refused message may take as `serialize` writes it, for the
# answer to carry it back; with a longer one the message is dropped.
MAX_ANSWERED_ID = 1024


# Characters that show as nothing or as a blank and are not of a category `C`: the combining
# grapheme joiner, the Hangul fillers, two Khmer inherent vowels, the Mongolian variation
# selectors and vowel separator, the blank Braille pattern, the variation selectors, the object
# replacement character, which stands where something else was, the two blank Egyptian
# hieroglyphs, the Khitan filler and the null notehead of musical notation. White space is not
# here: a space in a name is seen by what stands around it. A character that joins or stacks the
# letters of its script is not here either: what it does there is seen.
_UNSEEN = frozenset(
    {
        0x034F,
        0x115F,
        0x1160,
        0x17B4,
        0x17B5,
        *range(0x180B, 0x1810),
        0x2800,
        0x3164,
        *range(0xFE00, 0xFE10),
        0xFFA0,
        0xFFFC,
        0x13441,
        0x13442,
        0x16FE4,
        0x1D159,
        *range(0xE0100, 0xE01F0),
    }
)


def cannot_be_shown(char: str) -> bool:
    """True when a person cannot be shown `char`, one character, safely: its Unicode category
    starts with `C` (controls, format characters such as directional overrides and zero-width
    characters, surrogates, private use, unassigned), it is a line or paragraph separator, or
    it is one of `_UNSEEN`, which show as nothing or as a blank.

    This is the one definition. A proposal shows such a character replaced, and `GuardConfig`
    and the loader of the config file refuse a name that holds one: the person who reads the
    name would read another. `fold_shown` leaves such a character out of a comparison."""
    category = unicodedata.category(char)
    return category[0] == "C" or category in ("Zl", "Zp") or ord(char) in _UNSEEN


@functools.lru_cache(maxsize=65536)
def _letters(char: str) -> str:
    """What `char`, one character, folds to: the letters, digits and underscores it stands for,
    taken apart, in the case of the fold, or nothing.

    Its marks are dropped, and so is what `cannot_be_shown`, and so is the iota, which is what a
    change of case makes of one mark, U+0345. The result is taken apart again because the
    recorder's fold composes: a Hangul syllable and its letters are the same here."""
    apart = unicodedata.normalize("NFKD", char)
    kept = "".join(
        part
        for part in apart
        if not (unicodedata.category(part)[0] == "M" or cannot_be_shown(part))
    )
    return unicodedata.normalize("NFKD", fold(kept)).replace("\u03b9", "")


def fold_shown(text: str) -> str:
    """The fold by which the guard compares names: what each character folds to (`_letters`),
    one after another. Two names look alike when these folds are equal.

    No character changes what another one folds to, so nothing that stands between a letter and
    its mark keeps the two apart, and it makes no difference in which order a server drops
    characters nobody sees, normalizes and changes case. The time grows with the length."""
    return "".join(map(_letters, text))


def _folds(names: Iterable[str]) -> frozenset[str]:
    """The folds of names the guard knows: its own and those of its config."""
    return frozenset(fold_shown(name) for name in names)


def _fold_name(name: str) -> str:
    """The fold of a tool name: `fold_shown` without the underscore. What is left is letters
    and digits, whatever connector, dash, minus sign or white space joined them."""
    return fold_shown(name).replace("_", "")


def _short(text: str) -> bool:
    """`text` has at most MAX_FOLDED characters."""
    return len(text) <= MAX_FOLDED


def _plain(text: str) -> bool:
    """Every character of `text` is printable ASCII, U+0020 to U+007E. A server may drop another
    one or replace it before it matches a name, and which ones depends on the server."""
    return text.isascii() and text.isprintable()


def _known(text: str) -> bool:
    """This Python's Unicode data knows every character of `text`: none is of category `Cn`.
    What another one folds to in a later version of Unicode cannot be told.

    This is asked of the names that may be in any script: the argument names of a call, the
    properties of a tool and the names of the config. A tool name of a call, its method and its
    keys are asked for more, `_plain`."""
    return text.isascii() or "Cn" not in map(unicodedata.category, text)


def looks_like(text: str, name: str) -> bool:
    """True when `text` is `name` or looks like it: their folds are equal, or `text` is one the
    guard does not fold, because it is too long or has a character not known here.

    This is for the places that have no session: a property of a tool, a name of the config and
    an entry of the config file. What a client sends goes through `Guard._looks_like` (an argument
    name), `Guard._looks_like_method` (the method), `Guard._looks_like_protocol` (a key) or
    `Guard._check_lookalike_name` (a tool name), where the rules are checks of the guard.
    """
    return not (_short(text) and _known(text)) or fold_shown(text) == fold_shown(name)


_CALL = "tools/call"
_INVALID_REQUEST = -32600  # JSON-RPC's "Invalid Request"
_CALL_FOLDED = frozenset({_fold_name(_CALL)})
_MESSAGE_KEYS = ("jsonrpc", "id", "method", "params")
_MESSAGE_FOLDED = _folds(_MESSAGE_KEYS)
_PARAMS_KEYS = ("name", "arguments")
_PARAMS_FOLDED = _folds(_PARAMS_KEYS)
_PARAMS_FOLD = _folds(("params",))
_ARGUMENTS_FOLD = _folds(("arguments",))
_UNBOUND_PARAMS = ("name", "arguments", "_meta")
_JSON_TYPES = (dict, list, str, int, float, bool, type(None))
_JSON_SCALARS = (str, int, float, bool, type(None))
_WORD = re.compile(r"[A-Za-z0-9_]{1,64}")
_TOKEN = re.compile(r"[A-Za-z0-9_-]{1,256}")


class _Marker:
    """The type of `OVERSIZE` and of the value that stands for a key that is not there."""

    __slots__ = ("_name",)

    def __init__(self, name: str) -> None:
        self._name = name

    def __repr__(self) -> str:
        return self._name


OVERSIZE = _Marker("OVERSIZE")
_ABSENT = _Marker("ABSENT")


def _member(mapping: object, key: str) -> Any:
    """`mapping[key]` when `mapping` is exactly a dict that has the key, else `_ABSENT`."""
    if type(mapping) is dict and key in mapping:
        return mapping[key]
    return _ABSENT


def _readable_id(message: object) -> bool:
    """True when `message` is exactly a dict with an id that pairing accepts."""
    return id_kind(_member(message, "id")) is not None


def _answered_id(message: object) -> Any:
    """The id a refusal of `message` writes back, else `_ABSENT`. It is the id when `message` is
    exactly a dict whose `id` is exactly an int or exactly a str that can be one line a strict
    reader reads, within a bound: an int whose JSON has at most `MAX_ANSWERED_ID` characters
    (this Python writes no int of more than 4300 digits at all), or a str that is strict UTF-8,
    with no lone surrogate, whose JSON as `serialize` writes it has at most `MAX_ANSWERED_ID`
    characters. Every id that pairing accepts is one."""
    request_id = _member(message, "id")
    if type(request_id) is not int and type(request_id) is not str:
        return _ABSENT
    try:
        if type(request_id) is str:
            request_id.encode("utf-8")
        if len(json.dumps(request_id, ensure_ascii=True)) > MAX_ANSWERED_ID:
            return _ABSENT
    except ValueError:  # UnicodeEncodeError is one, and so is the int-to-str limit
        return _ABSENT
    return request_id


def is_message(item: object) -> bool:
    """True when `item` is clearly a message: exactly a dict that is a request or a
    notification, whose `method` is exactly a str, or an answer, which has no `method`, has an
    `id` (null too) and has exactly one of `result` and `error`. Only the presence of the keys
    and the type of `method` are read, nothing inside them."""
    if type(item) is not dict:
        return False
    if "method" in item:
        return type(item["method"]) is str
    return "id" in item and ("result" in item) != ("error" in item)


_REQUEST_KEYS = frozenset({"jsonrpc", "id", "method", "params"})
_ANSWER_KEYS = frozenset({"jsonrpc", "id", "result", "error"})


def only_message_keys(item: object) -> bool:
    """True when `item` is exactly a dict and every key at its top is exactly a str and one of
    the keys of its kind: with a `method` key, `jsonrpc`, `id`, `method` and `params`, those of
    a request or a notification; without one, `jsonrpc`, `id`, `result` and `error`, those of an
    answer. Only the keys at the top are read, nothing inside their values."""
    if type(item) is not dict:
        return False
    kind = _REQUEST_KEYS if "method" in item else _ANSWER_KEYS
    return all(type(key) is str and key in kind for key in item)


def is_version_2(item: object) -> bool:
    """True when `item` is exactly a dict with the key `jsonrpc` whose value is exactly a str
    equal to "2.0", as MCP requires of every message: not the number 2 or 2.0, not "2" or
    "2.0 ", not null, not a subclass of str, and not absent. Only that value is read, nothing
    else of the message."""
    if type(item) is not dict or "jsonrpc" not in item:
        return False
    version = item["jsonrpc"]
    return type(version) is str and version == "2.0"


_CHANGING_KEYS = frozenset({"__proto__", "<<", "json_class"})
_CONTAINERS = (dict, list)


def changes_objects(value: object) -> bool:
    """True when some object in `value`, at any depth of objects and lists, has a key that
    some servers read as a change to that object rather than as a name: `__proto__`, `<<` or
    `json_class`, or `constructor` whose value is an object with the key `prototype`.

    A key is matched exactly; one that holds such a name as a part, or in another case, is a
    name. Values are judged by their exact type, as everywhere in the guard: an object is
    exactly a dict and a list exactly a list, as a parser makes them. Each is read once, so a
    value that holds itself ends. The work is iterative and grows with the size of `value`.
    """
    stack = [value]
    seen: set[int] = set()
    while stack:
        item = stack.pop()
        if id(item) in seen:
            continue
        seen.add(id(item))
        if type(item) is dict:
            if not _CHANGING_KEYS.isdisjoint(item):
                return True
            inner = item.get("constructor")
            if type(inner) is dict and "prototype" in inner:
                return True
            stack.extend(inner for inner in item.values() if type(inner) in _CONTAINERS)
        elif type(item) is list:
            stack.extend(inner for inner in item if type(inner) in _CONTAINERS)
    return False


def _scan(template: str) -> tuple[tuple[bool, str], ...]:
    """The parts of a template, in order: `(False, text)` and `(True, placeholder name)`.

    A placeholder is `{`, 1 to 64 of `[A-Za-z0-9_]`, `}`. Nothing else is syntax. A `{` that
    does not start a placeholder, or a `}` that does not end one, raises `ValueError`, and so
    does a placeholder that follows another with no text between them: `{a}{b}` would show 1
    and 23 as it shows 12 and 3.
    """
    parts: list[tuple[bool, str]] = []
    text: list[str] = []
    index = 0
    while index < len(template):
        char = template[index]
        if char == "{":
            end = template.find("}", index)
            name = template[index + 1 : end] if end != -1 else ""
            if _WORD.fullmatch(name) is None:
                raise ValueError(_BAD_TEMPLATE)
            if text:
                parts.append((False, "".join(text)))
                text = []
            elif parts:
                raise ValueError(_BAD_TEMPLATE)
            parts.append((True, name))
            index = end + 1
        elif char == "}":
            raise ValueError(_BAD_TEMPLATE)
        else:
            text.append(char)
            index += 1
    if text:
        parts.append((False, "".join(text)))
    return tuple(parts)


_BAD_TEMPLATE = "guard: a template may hold text and {name} placeholders and no other brace"


def _text_mapping(value: object, refusal: str) -> Mapping[str, str]:
    """A read-only copy of `value`, which must map exact strings to exact strings."""
    try:
        copied = dict(value)  # type: ignore[call-overload]
    except (TypeError, ValueError):
        raise ValueError(refusal) from None
    if any(type(key) is not str or type(item) is not str for key, item in copied.items()):
        raise ValueError(refusal)
    return MappingProxyType(copied)


@dataclass(frozen=True)
class GuardConfig:
    """What a session's guard is set up with.

    `tools` are the guarded tool names, exact. `expires_s` is how long a token lasts, 30 to
    3600. `max_calls` is the most `tools/call` lines the session forwards, or None for no cap.
    `token_param` is the argument a confirming call carries its token in. `proposals` maps a
    tool to its template and `idempotency` maps a tool to the parameter that is filled when a
    confirmed call has none.

    The constructor checks nothing a file would need checked; it refuses, with a `ValueError` whose
    message is fixed, what would make the guard unsound: a value of the wrong type, a template
    with a brace outside a `{name}` placeholder, a `token_param` that is not 1 to 64 of
    `[A-Za-z0-9_]`, a template in which two placeholders touch, a `token_param` or an
    idempotency parameter that is a key which changes objects (`__proto__`, `<<` or
    `json_class`, see `changes_objects`), because the guard writes an idempotency parameter into
    a confirmed call and refuses every confirmation with such a key, an idempotency parameter
    that looks like the token parameter (`looks_like`), a tool name or an idempotency parameter
    with a character that `cannot_be_shown` or with white space at either end, an `expires_s`
    outside 30..3600 and a `max_calls` below 1. The two mappings are copied and cannot be
    changed afterward.

    A person who reads a name does not see such a character or such white space, and takes it
    for the name without it. Under that name every call would be refused as a look-alike, so the
    tool could not be used, and an idempotency value would go to a parameter the tool does not
    have.
    """

    tools: frozenset[str]
    expires_s: int = 300
    max_calls: int | None = None
    token_param: str = "confirm_token"
    proposals: Mapping[str, str] = field(default_factory=dict)
    idempotency: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if type(self.tools) is not frozenset or any(type(name) is not str for name in self.tools):
            raise ValueError("guard: tools must be a frozenset of strings")
        if any(cannot_be_shown(char) for name in self.tools for char in name):
            raise ValueError("guard: a tool name must not hold a character that cannot be shown")
        if any(name != name.strip() for name in self.tools):
            raise ValueError("guard: a tool name must not start or end with white space")
        if type(self.expires_s) is not int or not MIN_EXPIRES_S <= self.expires_s <= MAX_EXPIRES_S:
            raise ValueError("guard: expires_s must be an integer from 30 to 3600")
        if self.max_calls is not None and (type(self.max_calls) is not int or self.max_calls < 1):
            raise ValueError("guard: max_calls must be None or an integer from 1")
        if type(self.token_param) is not str or _WORD.fullmatch(self.token_param) is None:
            raise ValueError("guard: token_param must be 1 to 64 letters, digits or underscores")
        if self.token_param in _CHANGING_KEYS:
            raise ValueError(
                "guard: token_param must not be __proto__ or json_class: some servers read such "
                "a key as a change to an object, not as a name; give it another name"
            )
        proposals = _text_mapping(
            self.proposals, "guard: proposals must map tool names to templates, all strings"
        )
        for template in proposals.values():
            _scan(template)
        idempotency = _text_mapping(
            self.idempotency,
            "guard: idempotency must map tool names to parameter names, all strings",
        )
        if any(name in _CHANGING_KEYS for name in idempotency.values()):
            raise ValueError(
                "guard: an idempotency parameter must not be __proto__, << or json_class: some "
                "servers read such a key as a change to an object, not as a name; leave the tool "
                "out of idempotency or name another parameter"
            )
        if any(looks_like(name, self.token_param) for name in idempotency.values()):
            raise ValueError(
                "guard: an idempotency parameter must not be the token parameter or look like it"
            )
        if any(cannot_be_shown(char) for name in idempotency.values() for char in name):
            raise ValueError(
                "guard: an idempotency parameter must not hold a character that cannot be shown"
            )
        if any(name != name.strip() for name in idempotency.values()):
            raise ValueError(
                "guard: an idempotency parameter must not start or end with white space"
            )
        object.__setattr__(self, "proposals", proposals)
        object.__setattr__(self, "idempotency", idempotency)


_BOX = "\ufffd"
_REPLACED_NOTE = "Characters that cannot be shown were replaced with " + _BOX + "."
_NOT_GIVEN = "[not given]"
_NOT_SHOWN_HEAD = "Arguments not shown above:"
_ARGUMENTS_LEFT_OUT = "Arguments not shown: "
_BESIDE_HEAD = "Beside its arguments the call carries, as part of what is confirmed:"
_BESIDE_LEFT_OUT = "More beside its arguments, not shown: "


def _clean(text: str, keep: str = "") -> str:
    """`text` with every character that `cannot_be_shown` replaced by U+FFFD. Characters in
    `keep` are left alone."""
    return "".join(_BOX if char not in keep and cannot_be_shown(char) else char for char in text)


def _cut(text: str) -> tuple[str, str]:
    """The first MAX_VALUE_CHARS characters of `text`, and the fixed words that say how many
    were left out (empty when none were)."""
    if len(text) <= MAX_VALUE_CHARS:
        return text, ""
    return text[:MAX_VALUE_CHARS], _cut_note(len(text) - MAX_VALUE_CHARS)


def _cut_note(left_out: int) -> str:
    return " [cut; characters left out: " + str(left_out) + "]"


def _piece(text: str) -> tuple[str, bool]:
    """`text` as a proposal shows it, cut and then cleaned, and whether cleaning changed it."""
    head, note = _cut(text)
    cleaned = _clean(head)
    return cleaned + note, cleaned != head


def _json(value: object) -> str:
    """A value as compact JSON, keys sorted, characters outside ASCII as they are."""
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def proposal(
    config: GuardConfig,
    tool: str,
    arguments: dict[str, Any],
    *,
    beside: dict[str, Any] | None = None,
) -> str:
    """What a person is shown for a held call of `tool` with `arguments`. `beside` is what the
    call carries in `params` beside them and a token binds: `_beside(params)`.

    The rule: a proposal shows every value it is given or says how much it left out. A value
    that is cut says how many of its characters are missing, and values that do not fit are
    counted.

    Client text is shown to a person here, so it is cut and cleaned first. A value is rendered
    as compact JSON with sorted keys, cut at 200 characters with the number left out stated,
    and cleaned: every character that `cannot_be_shown` becomes U+FFFD. JSON has already
    escaped the ASCII controls, so a newline inside a value is the two characters of its
    escape. A name is rendered as a JSON string, cut and cleaned the same way, so it starts
    with a quotation mark wherever it stands and cannot read as words of the guard. The tool
    name, which is a configured one, is cut and cleaned without the JSON.

    Without a template for the tool: a first line with the tool name, then one line per
    top-level argument, `"name": value`, in the client's order, or a line that says there are
    no arguments.

    With a template: the text of the template, each `{name}` replaced by the rendered value of
    the top-level argument `name`, or by fixed words when the call has none. The template's own
    text is cleaned too, line feeds aside. The rendering is cut at 3,000 characters, or
    earlier, never under 2,799, when what is beside the arguments takes 800 or more. Then
    every argument that no placeholder before the cut shows is listed under a line of the
    guard's own, `"name": value` like those of a proposal without a template. A value whose
    placeholder the cut goes through counts as not shown. A rendered value is never read again
    as a template, and no text is ever given to `str.format`, to `%` or to any other
    evaluation.

    When the call carries anything beside its arguments, it is listed after them in the same
    form, in the order of `beside`, which for a held call is the order the client sent, under
    a line that says it is part of what is confirmed. This part is at most 1,000 characters
    and takes its room first, so large arguments cannot push it out. The longest line there is
    fits in it, so it always shows at least one.

    The whole proposal is at most 4,000 characters. Lines are shown from the first on while
    they fit, and a line counts the rest. A last line says that characters were replaced, when
    one that is shown was.

    Letters are shown as they are. A strong right-to-left letter is kept, and a display that
    orders text by direction can then show what stands beside it (digits, punctuation) in
    another order than the one it has in the value.
    """
    carried = {} if beside is None else beside
    for mapping in (arguments, carried):
        if type(mapping) is not dict or any(type(name) is not str for name in mapping):
            raise TypeError("arguments, and what is beside them, are dicts with string keys")
    last: list[str] = []
    replaced = False
    if carried:
        room = MAX_BESIDE_CHARS - len(_BESIDE_HEAD)
        lines, replaced = _value_lines(carried, _BESIDE_LEFT_OUT, room, 0, {})
        last = [_BESIDE_HEAD, *lines]
    size = sum(1 + len(line) for line in last)
    pieces: dict[str, tuple[str, str]] = {}  # of the arguments, each rendered once
    template = config.proposals.get(tool)
    if template is None:
        shown, in_head = _piece(tool)
        head, rest = "Tool: " + shown, arguments
        first = [head] if arguments else [head, "No arguments."]
    else:
        limit = min(MAX_TEMPLATE_CHARS, MAX_PROPOSAL_CHARS - MAX_FIXED_CHARS - size)
        body, rest, in_head = _rendered(_scan(template), arguments, limit, pieces)
        first = [body, _NOT_SHOWN_HEAD] if rest else [body]
    replaced = replaced or in_head
    if rest:
        room = MAX_PROPOSAL_CHARS - len("\n".join(first)) - size
        note = 1 + len(_REPLACED_NOTE)
        lines, in_lines = _value_lines(
            rest,
            _ARGUMENTS_LEFT_OUT,
            room - note if replaced else room,
            0 if replaced else note,
            pieces,
        )
        first.extend(lines)
        replaced = replaced or in_lines
    return "\n".join([*first, *last, *([_REPLACED_NOTE] if replaced else [])])


def _shown_value(value: object) -> tuple[str, str]:
    """A value as a proposal shows it, compact JSON, cut and then cleaned, and the same text
    before cleaning, of equal length."""
    head, note = _cut(_json(value))
    return _clean(head) + note, head + note


def _value_lines(
    values: dict[str, Any], left_out: str, room: int, note: int, pieces: dict[str, tuple[str, str]]
) -> tuple[list[str], bool]:
    """One line `"name": value` for each of the first of `values`, as many as fit, and when
    that is not all of them a line of `left_out` with the number of the others. With them,
    whether a character in a line was replaced.

    `room` is the most characters all of it may take, one line feed before each line included.
    `note` is what a replaced character costs elsewhere in the proposal, out of the same room.
    `pieces` holds what `_shown_value` gave for values that are rendered already.
    The caller leaves room for the line that counts, which is always there when it is due.
    """
    lines: list[str] = []
    marks: list[bool] = []
    used = 0
    for name, value in values.items():
        shown_name, in_name = _piece(_json(name))
        shown_value, given = pieces[name] if name in pieces else _shown_value(value)
        lines.append(shown_name + ": " + shown_value)
        marks.append(in_name or shown_value != given)
        used += 1 + len(lines[-1])
        if used > room:
            break
    while True:
        others = len(values) - len(lines)
        counted = [left_out + str(others) + "."] if others else []
        needed = used + sum(1 + len(line) for line in counted) + (note if any(marks) else 0)
        if needed <= room or not lines:
            return [*lines, *counted], any(marks)
        used -= 1 + len(lines.pop())
        marks.pop()


def _rendered(
    parts: tuple[tuple[bool, str], ...],
    arguments: dict[str, Any],
    limit: int,
    pieces: dict[str, tuple[str, str]],
) -> tuple[str, dict[str, Any], bool]:
    """A template with its placeholders filled, cut at `limit` characters with the number left
    out stated; the arguments it does not show; and whether a character of it was replaced.

    A value is rendered once, however many placeholders name it, and kept in `pieces`."""
    # `shown` and `given` are the same text after and before cleaning, of equal length, so
    # comparing their kept parts says whether a replaced character is among what is shown.
    shown: list[str] = []
    given: list[str] = []
    length = 0
    ends: list[tuple[str, int]] = []
    for is_placeholder, text in parts:
        if not is_placeholder:
            shown.append(_clean(text, keep="\n"))
            given.append(text)
        elif text in arguments:
            if text not in pieces:
                pieces[text] = _shown_value(arguments[text])
            shown.append(pieces[text][0])
            given.append(pieces[text][1])
        else:
            shown.append(_NOT_GIVEN)
            given.append(_NOT_GIVEN)
        length += len(shown[-1])
        if is_placeholder and text in arguments:
            ends.append((text, length))
    kept = min(length, limit)
    body = "".join(shown)[:kept]
    replaced = body != "".join(given)[:kept]
    if length > kept:
        body += _cut_note(length - kept)
    whole = {name for name, end in ends if end <= kept}
    return body, {name: arguments[name] for name in arguments if name not in whole}, replaced


@dataclass(frozen=True)
class Decision:
    """What to do with one client line.

    `kind` is one of `KINDS`: `forward` (send the upstream the bytes the client sent),
    `rewrite` (send it `line` instead), `answer` (write `line`, a JSON-RPC response, to the
    client and forward nothing) or `drop` (forward nothing, answer nothing).

    An `answer` is a tool result for a `tools/call` and a JSON-RPC error for any other request.

    `line` is the bytes to write for a `rewrite` or an `answer`, and None otherwise. It is
    `serialize(message)`, made once, by the guard, from the values it checked. The caller
    writes `line` and never serializes `message` again: the `message` of a rewrite shares its
    nested values with the message the caller parsed, so it can change after the decision,
    and `line` cannot.

    `guard` is None, `"held"`, `"confirmed"` or `"refused"`; `cause` is None or one of
    `CAUSES`; `tool` is the configured name of the guarded tool the call named exactly, else
    None, so it is never a string the client chose that is not a configured name. It is None
    on an `internal` refusal.

    The repr leaves `message` and `line` out: those of a held call carry its token.
    """

    kind: str
    message: dict[str, Any] | None = field(default=None, repr=False)
    guard: str | None = None
    cause: str | None = None
    tool: str | None = None
    line: bytes | None = field(default=None, repr=False)


_FORWARD = Decision("forward")


def _result(request_id: object, text: str) -> dict[str, Any]:
    """A JSON-RPC response that carries a tool result with one text block, `isError` true and
    `resultType` "complete", in that order.

    `isError` is true because nothing was done, and because a client that checks a successful
    result against the tool's output schema skips that check for an error result. `resultType`
    is there because MCP requires it of every result from protocol version 2026-07-28 on; a
    client of an earlier version ignores the key.
    """
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "result": {
            "content": [{"type": "text", "text": text}],
            "isError": True,
            "resultType": "complete",
        },
    }


def _error(request_id: object, text: str) -> dict[str, Any]:
    """A JSON-RPC response that is an error with one sentence and no `data`: the answer to a
    refused request that is not a `tools/call`."""
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": _INVALID_REQUEST, "message": text},
    }


def _held_text(shown: str, token: str, expires_s: int, token_param: str) -> str:
    """The text of a held answer: that nothing was done, the proposal, the token, the seconds
    it lasts and what to do next. Every line of the proposal is indented, so no client text
    starts a line at the margin, where the guard's own lines are."""
    return "\n".join(
        [
            "Nothing was done. VetLayer is holding this call until it is confirmed.",
            "",
            "Proposal:",
            *["  " + line for line in shown.split("\n")],
            "",
            "Confirmation token: " + token,
            "The token works once and lasts " + str(expires_s) + " seconds.",
            "",
            "Next: show the proposal to the user. If the user agrees, send the same call again "
            'with the token added as the argument "' + token_param + '".',
        ]
    )


def _beside(params: dict[str, Any]) -> dict[str, Any]:
    """What a call carries in `params` beside its name and its arguments, and what a token
    binds with them: every key but `name`, `arguments` and `_meta`, in the client's order."""
    return {key: value for key, value in params.items() if key not in _UNBOUND_PARAMS}


def _digest(params: dict[str, Any], arguments: dict[str, Any], token_param: str) -> bytes:
    """SHA-256 over the canonical JSON of what a token is bound to beside the tool: the
    arguments without the token parameter, and `_beside(params)`. Sorted keys, no spaces,
    ASCII, no value JSON cannot say. `1` and `1.0` are different values, and so are `true` and
    `1`."""
    bound = {
        "arguments": {key: value for key, value in arguments.items() if key != token_param},
        "params": _beside(params),
    }
    canonical = json.dumps(
        bound, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    )
    return hashlib.sha256(canonical.encode("ascii")).digest()


def serialize(message: dict[str, Any]) -> bytes:
    """The exact bytes of a rewritten call or of an answer: one line of ASCII that ends in a
    line feed.

    It is `json.dumps(message, ensure_ascii=True, separators=(",", ":"), allow_nan=False)`
    encoded as ASCII, then `b"\\n"`: keys in the order the dict holds them, no white space,
    every character outside ASCII as a `\\uXXXX` escape. A number JSON cannot say raises
    `ValueError`.
    """
    text = json.dumps(message, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    return text.encode("ascii") + b"\n"


def names_token_param(config: GuardConfig, property_name: object) -> bool:
    """True when a tool's own property is the token parameter or looks like it, so the tool
    cannot be guarded with that parameter (`looks_like`). A name that is not exactly a str
    counts as one."""
    return type(property_name) is not str or looks_like(property_name, config.token_param)


def _may_name_token_param(config: GuardConfig, schema: object) -> bool:
    """True when a schema names the token parameter, or a look-alike, in `required`, or as a key
    or a name in `dependentRequired` or `dependencies`, or when that cannot be told: `required`
    is not a list of str, or one of the other two is not a dict of such lists."""
    required = _member(schema, "required")
    named = [] if required is _ABSENT else [required]
    for key in ("dependentRequired", "dependencies"):
        dependents = _member(schema, key)
        if dependents is _ABSENT:
            continue
        if type(dependents) is not dict:
            return True
        named += [list(dependents), *dependents.values()]
    return any(
        type(names) is not list or any(names_token_param(config, name) for name in names)
        for names in named
    )


def is_template(text: object) -> bool:
    """True when `text` is exactly a str that `GuardConfig` takes as a template: text and
    `{name}` placeholders, a name being 1 to 64 of `[A-Za-z0-9_]`, and no other brace."""
    if type(text) is not str:
        return False
    try:
        _scan(text)
    except ValueError:
        return False
    return True


@dataclass(frozen=True)
class _Entry:
    """One outstanding proposal: its token, what the token is bound to, and when it was made."""

    serial: int
    token: bytes = field(repr=False)
    tool: str
    digest: bytes
    issued: float


def _new_token() -> str:
    return secrets.token_urlsafe(32)


TOKEN_PARAM_SENTENCE = (
    "The confirmation token from the proposal for this call. Leave it out on the first call."
)
GUARDED_TOOL_SENTENCE = (
    "VetLayer guards this tool: a call without a confirmation token does nothing and returns a "
    "proposal to show the user and a token; calling again with the same arguments and that "
    "token runs it."
)
# Top-level keys of a tool's input schema beside which an added property can be invalid or
# mean nothing.
_UNSAFE_SCHEMA_KEYS = (
    "oneOf",
    "anyOf",
    "allOf",
    "not",
    "$ref",
    "if",
    "then",
    "else",
    "patternProperties",
    "propertyNames",
    "maxProperties",
    "unevaluatedProperties",
    "dependentSchemas",
    "const",
    "enum",
    "$dynamicRef",
    "$recursiveRef",
    "extends",
    "disallow",
)


class FirstToolList:
    """Whether the server's first complete tool list names every guarded tool, so that a name
    with a typo or a look-alike letter can be told of when a session starts.

    It decides nothing about a line of the client and is not needed by `Guard`. A list can come
    in pages. A chain of pages starts with the answer to a `tools/list` request without a cursor
    and goes on with the answer to a request whose cursor is exactly the `nextCursor` of the
    chain's last page; the list is complete with a page that has none. A cursor that is null is
    none. There is one chain: a new first page takes the place of the chain before it. The first
    list that is complete decides, and nothing is looked at after it.

    What it keeps is one chain: the names not met yet and one cursor, which is no longer than the
    line it came in. It is not thread-safe.
    """

    FIRST: Final = 0  # the place of a first page; the pages after it count up and never repeat

    def __init__(self, tools: frozenset[str]) -> None:
        self._tools = tools
        self._missing = tools  # the guarded names on no page of the chain
        self._cursor: str | None = None  # of the chain's last page; None while there is no chain
        self._next = self.FIRST  # the place of the page that would go on with the chain
        self._decided = False

    def asked(self, message: object) -> int | None:
        """The place in the chain of the answer to a `tools/list` request that is about to be
        forwarded, for `answered`; None when it has none."""
        if self._decided:
            return None
        params = _member(message, "params")
        if params is _ABSENT or params is None:
            return self.FIRST
        if type(params) is not dict:
            return None
        cursor = _member(params, "cursor")
        if cursor is _ABSENT or cursor is None:
            return self.FIRST
        if type(cursor) is str and self._cursor is not None and cursor == self._cursor:
            return self._next
        return None

    def answered(self, place: int | None, message: object) -> bool:
        """Take the server's answer to the request that was given `place`. True, at most once,
        when it completes the first list and a guarded name is on none of its pages.

        A name is on a page when an element of `tools` is exactly a dict whose `name` is exactly
        a str and that name, as for `Guard.tool_list_answer`. An answer that cannot be read
        changes nothing: one with an `error`, one whose `result` is not exactly a dict with a
        `tools` that is exactly a list, and one whose `nextCursor` is neither null nor exactly a
        str. Nor does one that the chain has gone on without.
        """
        if self._decided or place is None or place not in (self.FIRST, self._next):
            return False
        result = _member(message, "result")
        tools = _member(result, "tools")
        if type(tools) is not list or "error" in message:  # type: ignore[operator]
            return False
        cursor = _member(result, "nextCursor")
        whole = cursor is _ABSENT or cursor is None
        if not whole and type(cursor) is not str:
            return False
        missing = set(self._tools if place == self.FIRST else self._missing)
        for entry in tools:
            name = _member(entry, "name")
            if type(name) is str:
                missing.discard(name)
        self._decided = whole
        self._missing = frozenset(missing)
        self._cursor = None if whole else cursor
        self._next += 1
        return whole and bool(missing)


class Guard:
    """One session's guard. `decide` is given every client line, in order, by one caller.

    `clock` returns seconds from a monotonic clock; the guard reads time no other way.
    `new_token` makes one token per held call.
    """

    def __init__(
        self,
        config: GuardConfig,
        clock: Callable[[], float],
        new_token: Callable[[], str] = _new_token,
    ) -> None:
        if type(config) is not GuardConfig:
            raise ValueError("guard: a Guard needs a GuardConfig")
        self._config = config
        self._clock = clock
        self._new_token = new_token
        self._guarded_folded = frozenset(_fold_name(name) for name in config.tools)
        self._token_folded = _folds((config.token_param,))
        self._outstanding: dict[int, _Entry] = {}
        self._spent: dict[bytes, None] = {}
        self._taken: set[str] = set()
        self._serial = 0
        self._forwarded_calls = 0
        self._dropped = 0
        self._lists_extended = 0
        self._tools_left = 0
        self._lists_unreadable = 0

    def __repr__(self) -> str:
        return (
            f"Guard(outstanding={len(self._outstanding)}, spent={len(self._spent)}, "
            f"forwarded_calls={self._forwarded_calls}, dropped={self._dropped})"
        )

    @property
    def dropped(self) -> int:
        """How many lines were dropped: not forwarded and not answered."""
        return self._dropped

    @property
    def forwarded_calls(self) -> int:
        """How many `tools/call` lines were forwarded."""
        return self._forwarded_calls

    def mark_token_param_taken(self, tool: str) -> None:
        """Record that a guarded tool has a parameter of its own that is the token parameter
        or looks like it (`names_token_param`): every later call of the tool is refused,
        cause `token_param_taken`. A name that is not exactly a guarded one changes nothing."""
        if type(tool) is str and tool in self._config.tools:
            self._taken.add(tool)

    @property
    def lists_extended(self) -> int:
        """How many `tools/list` answers `tool_list_answer` gave a changed message for."""
        return self._lists_extended

    @property
    def tools_left(self) -> int:
        """How many entries of guarded tools `tool_list_answer` left as the server sent them."""
        return self._tools_left

    @property
    def lists_unreadable(self) -> int:
        """How many answers `tool_list_answer` could not read."""
        return self._lists_unreadable

    def tool_list_answer(self, message: object) -> dict[Any, Any] | None:
        """What the client is to get in place of the server's answer to a `tools/list`, or None
        when the answer is to be relayed as the server sent it. It never raises.

        The answer is read only when `message` is exactly a dict whose `result` is exactly a
        dict whose `tools` is exactly a list. Any other answer, and one this method fails on,
        cannot be read: it gives None and is counted in `lists_unreadable`.

        An element of `tools` is looked at when it is exactly a dict whose `name` is exactly a
        str and a guarded name; a name that only looks like a guarded one is not. For such an
        entry:

        - When `inputSchema` is exactly a dict whose `properties` is exactly a dict with a key
          that is the token parameter or looks like it (`names_token_param`), the tool is
          marked (`mark_token_param_taken`), and the entry is left as it is and counted in
          `tools_left`.
        - Otherwise the entry is left as it is and counted in `tools_left` unless `inputSchema`
          is exactly a dict, its `type` is exactly `"object"`, its `properties` is exactly a
          dict or absent, it has none of the keys `oneOf`, `anyOf`, `allOf`, `not`, `$ref`,
          `if`, `then`, `else`, `patternProperties`, `propertyNames`, `maxProperties`,
          `unevaluatedProperties`, `dependentSchemas`, `const`, `enum`, `$dynamicRef`,
          `$recursiveRef`, `extends` and `disallow`, and `description` is absent or exactly a
          str. A tool whose entry is left is held all the same.
        - A schema whose `properties` are absent or do not hold the token parameter or a
          look-alike is left too when it names one in `required`, or as a key or a name in
          `dependentRequired` or `dependencies`: the server then takes an argument of that name
          that it does not declare. So is one in which that cannot be told, because `required`
          is not a list of str or one of the other two is not a dict of such lists. Such a tool
          is not marked.
        - Otherwise the entry is extended: `properties` gets the token parameter, last, with
          the value `{"type": "string", "description": TOKEN_PARAM_SENTENCE}`; a schema without
          `properties` gets them as its last key, with nothing else in them; and
          `description` becomes the server's text, one space and `GUARDED_TOOL_SENTENCE`, or
          that sentence alone when the server gave no text. `required` is not touched.

        When no entry was extended the result is None. Otherwise it is the server's message
        with the extended entries in place of the server's, counted in `lists_extended`:
        every other key and value is the server's, in the server's order, and the message
        given is not changed, because what differs is made of new dicts and a new list. The
        result is one `serialize` can write.
        """
        try:
            result = _member(message, "result")
            tools = _member(result, "tools")
            if type(tools) is not list:
                self._lists_unreadable += 1
                return None
            left = 0
            extended = 0
            entries: list[object] = []
            for entry in tools:
                given, kept = self._tool_entry(entry)
                entries.append(given)
                left += kept
                if given is not entry:
                    extended += 1
            answer = None
            if extended:
                changed = {
                    key: (entries if key == "tools" else value) for key, value in result.items()
                }
                answer = {
                    key: (changed if key == "result" else value) for key, value in message.items()
                }
                serialize(answer)
        except Exception:
            self._lists_unreadable += 1
            return None
        self._tools_left += left
        if answer is not None:
            self._lists_extended += 1
        return answer

    def _tool_entry(self, entry: object) -> tuple[object, int]:
        """One element of `tools` as the client is to get it, and how many entries of guarded
        tools were left as they are in it: the element itself and 0 when it is not the entry of
        a guarded tool, the element itself and 1 when it is one that is left, a new dict and 0
        when it is one that is extended."""
        name = _member(entry, "name")
        if type(name) is not str or name not in self._config.tools:
            return entry, 0
        schema = _member(entry, "inputSchema")
        properties = _member(schema, "properties")
        if type(properties) is dict:
            for key in properties:
                if names_token_param(self._config, key):
                    self.mark_token_param_taken(name)
                    return entry, 1
        elif properties is _ABSENT:
            properties = {}
        if _may_name_token_param(self._config, schema):
            return entry, 1
        kind = _member(schema, "type")
        description = _member(entry, "description")
        if not (
            type(properties) is dict
            and type(kind) is str
            and kind == "object"
            and not any(key in schema for key in _UNSAFE_SCHEMA_KEYS)
            and (description is _ABSENT or type(description) is str)
        ):
            return entry, 1
        token_property = {"type": "string", "description": TOKEN_PARAM_SENTENCE}
        new_properties = {**properties, self._config.token_param: token_property}
        new_schema = {**schema, "properties": new_properties}
        extended = {
            key: (new_schema if key == "inputSchema" else value) for key, value in entry.items()
        }
        if description is _ABSENT or description == "":
            extended["description"] = GUARDED_TOOL_SENTENCE
        else:
            extended["description"] = description + " " + GUARDED_TOOL_SENTENCE
        return extended, 0

    def decide_line(self, line: bytes, max_line: int) -> Decision:
        """The decision for one line of bytes: `OVERSIZE` when it is longer than `max_line`
        bytes, else what `parse_message` reads from it. A line that is not exactly `bytes`,
        and a `max_line` that is not exactly an int of 0 or more, give the `internal` drop.
        It raises no `Exception`."""
        try:
            if type(line) is not bytes:
                raise TypeError("a line is bytes")
            if type(max_line) is not int or max_line < 0:
                raise ValueError("the cap of a line is an int of 0 or more")
            message = OVERSIZE if len(line) > max_line else parse_message(line)
        except Exception:
            return self._check_exception_refuses(None)
        return self.decide(message)

    def decide(self, message: object) -> Decision:
        """The decision for one client line, given as `parse_message` returned it (a parsed
        value, `AMBIGUOUS` or `BLANK`) or as `OVERSIZE`. It raises no `Exception`."""
        try:
            return self._decide(message)
        except Exception:
            return self._check_exception_refuses(message)

    def decline(self, token: str) -> None:
        """Spend the open proposal with this token, if there is one: the person said no."""
        entry = self._find(token)
        if entry is not None:
            self._check_single_use(entry)

    def drop_expired(self) -> int:
        """Drop the proposals that have expired, and return how many are still open. A token
        dropped here is refused as unknown afterward, not as expired. Raises when the clock does
        not return a finite number."""
        for serial, entry in list(self._outstanding.items()):
            if not self._check_expiry(entry):
                del self._outstanding[serial]
        return len(self._outstanding)

    def _decide(self, message: object) -> Decision:
        """The rows of the decision, in the order the module's docstring gives them."""
        if not self._check_ambiguous_line(message):
            return self._drop("unreadable")
        if message is BLANK:
            return _FORWARD
        if type(message) is list:
            for item in message:
                self._spend_presented(item)
            if not self._check_unsafe_keys(message):
                return self._refuse("unsafe_key", message)
            if not self._check_batch(message):
                return self._drop("unreadable")
            if not self._check_message(message):
                return self._refuse("not_a_message", message)
            if not self._check_version(message):
                return self._refuse("jsonrpc_version", message)
            if not self._check_message_keys(message):
                return self._refuse("extra_key", message)
            return _FORWARD
        if type(message) is not dict:
            if not self._check_message(message):
                return self._refuse("not_a_message", message)
            if not self._check_version(message):
                return self._refuse("jsonrpc_version", message)
            return _FORWARD
        presented = self._spend_presented(message)
        if not self._check_unsafe_keys(message):
            return self._refuse("unsafe_key", message)
        if not self._check_lookalike_message_key(message):
            return self._refuse("lookalike", message)
        method = _member(message, "method")
        if not self._check_lookalike_method(method):
            return self._refuse("lookalike", message)
        if not self._check_message(message):
            return self._refuse("not_a_message", message)
        if not self._check_version(message):
            return self._refuse("jsonrpc_version", message)
        if not self._check_message_keys(message):
            return self._refuse("extra_key", message)
        if not (type(method) is str and method == _CALL):
            return _FORWARD
        if not self._check_call_id(message):
            return self._refuse("call_id", message)
        params = _member(message, "params")
        if not self._check_params_exact(params):
            return self._refuse("unreadable", message)
        if not self._check_lookalike_params_key(params):
            return self._refuse("lookalike", message)
        if not self._check_name_exact(params):
            return self._refuse("unreadable", message)
        if not self._check_arguments_exact(params):
            return self._refuse("unreadable", message)
        name = _member(params, "name")
        if not self._check_lookalike_name(name):
            return self._refuse("lookalike", message)
        arguments = _member(params, "arguments")
        if type(arguments) is not dict:
            arguments = {}
        tool = name if type(name) is str and name in self._config.tools else None
        if tool is not None and not self._check_values_exact(message):
            return self._refuse("unreadable", message, tool)
        if not self._check_lookalike_token_key(arguments):
            return self._refuse("lookalike", message, tool)
        if tool is not None:
            return self._guarded(message, params, tool, arguments, presented)
        if not self._check_cap():
            return self._refuse("cap", message)
        self._forwarded_calls += 1
        return _FORWARD

    def _spend_presented(self, message: object) -> dict[str, _Entry]:
        """The spending step: every outstanding proposal whose token `message` presents is
        spent, and returned under its token.

        A message presents a token when it is exactly a dict and the token is exactly a str
        that stands in it under `params`, then `arguments`, then the token parameter, each of
        the three spelled exactly or as a look-alike, and each of the first two exactly a
        dict. What the message is, and what becomes of it, plays no part.
        """
        spent: dict[str, _Entry] = {}
        protocol = self._looks_like_protocol
        for params in self._alike(message, "params", _PARAMS_FOLD, protocol):
            for arguments in self._alike(params, "arguments", _ARGUMENTS_FOLD, protocol):
                token_param = self._config.token_param
                for value in self._alike(
                    arguments, token_param, self._token_folded, self._looks_like
                ):
                    entry = self._find(value)
                    if entry is not None:
                        self._check_single_use(entry)
                        spent[value] = entry
        return spent

    def _looks_like(self, text: str, folded: frozenset[str]) -> bool:
        """True when `text`, an argument name out of a message, looks like a name whose fold is
        in `folded`. The guard folds what a client sent here, for the keys in
        `_looks_like_protocol`, for the method in `_looks_like_method` and for a tool name in
        `_check_lookalike_name`, each behind the checks of what can be folded: a string that
        cannot looks like every name."""
        if not self._check_fold_cap(text) or not self._check_fold_known(text):
            return True
        return fold_shown(text) in folded

    def _looks_like_method(self, text: str) -> bool:
        """True when `text`, a method, looks like `tools/call`. A method is folded as a tool
        name is (`_fold_name`), the underscore away too, because a server may build the name of
        a handler from the method and write `/` as `_`. One with a character outside printable
        ASCII, or too long to fold, looks like it."""
        if not self._check_fold_cap(text) or not self._check_plain(text):
            return True
        return _fold_name(text) in _CALL_FOLDED

    def _looks_like_protocol(self, text: str, folded: frozenset[str]) -> bool:
        """The same for a name of the protocol: a key of the message or a key of `params`. MCP
        has none outside printable ASCII, so one that is not looks like all."""
        if not self._check_fold_cap(text) or not self._check_plain(text):
            return True
        return fold_shown(text) in folded

    def _alike(
        self,
        mapping: object,
        name: str,
        folded: frozenset[str],
        looks_like: Callable[[str, frozenset[str]], bool],
    ) -> list[Any]:
        """The values of `mapping` under `name` and under every key that `looks_like` it, when
        `mapping` is exactly a dict; else none. `folded` holds the fold of `name`."""
        if type(mapping) is not dict:
            return []
        return [
            value
            for key, value in mapping.items()
            if type(key) is str and (key == name or looks_like(key, folded))
        ]

    def _twin_key(
        self,
        mapping: dict[Any, Any],
        names: tuple[str, ...],
        folded: frozenset[str],
        looks_like: Callable[[str, frozenset[str]], bool],
    ) -> bool:
        """True when a key of `mapping` is not one of `names` and `looks_like` one of them.
        `folded` holds the folds of `names`. A key that is not exactly a str is taken for a
        look-alike."""
        for key in mapping:
            if type(key) is not str:
                return True
            if key not in names and looks_like(key, folded):
                return True
        return False

    def _guarded(
        self,
        message: dict[Any, Any],
        params: dict[Any, Any],
        tool: str,
        arguments: dict[str, Any],
        presented: dict[str, _Entry],
    ) -> Decision:
        """A call that names a guarded tool exactly and can be read one way only."""
        value = _member(arguments, self._config.token_param)
        entry = presented.get(value) if type(value) is str else None
        if not self._check_readable_id(message):
            return self._refuse("call_id_range", message, tool)
        if not self._check_cap():
            return self._refuse("cap", message, tool)
        if not self._check_token_param_free(tool):
            return self._refuse("token_param_taken", message, tool)
        if not self._check_token_present(value):
            return self._hold(message, tool, params, arguments)
        if not self._check_token_known(value, entry):
            return self._refuse(self._unknown_or_used(value), message, tool)
        if not self._check_tool_bound(entry, tool):
            return self._refuse("other_tool", message, tool)
        if not self._check_arguments_bound(entry, params, arguments):
            return self._refuse("other_arguments", message, tool)
        if not self._check_expiry(entry):
            return self._refuse("expired", message, tool)
        rewritten = self._rewritten(message, params, arguments, value, tool)
        line = serialize(rewritten)
        self._forwarded_calls += 1
        return Decision("rewrite", rewritten, "confirmed", None, tool, line)

    def _rewritten(
        self,
        message: dict[Any, Any],
        params: dict[Any, Any],
        arguments: dict[str, Any],
        token: str,
        tool: str,
    ) -> dict[Any, Any]:
        """The confirmed call as the upstream gets it: the client's message, in new dicts,
        with the token parameter taken out of the arguments and, when the tool has an
        idempotency parameter the call does not carry, that parameter added last with the
        first 32 hex characters of the SHA-256 of the token."""
        forwarded = {
            key: value for key, value in arguments.items() if key != self._config.token_param
        }
        fill = self._config.idempotency.get(tool)
        if fill is not None and fill not in forwarded:
            forwarded[fill] = hashlib.sha256(token.encode("utf-8")).hexdigest()[:32]
        new_params = {
            key: (forwarded if key == "arguments" else value) for key, value in params.items()
        }
        return {key: (new_params if key == "params" else value) for key, value in message.items()}

    def _hold(
        self,
        message: dict[Any, Any],
        tool: str,
        params: dict[str, Any],
        arguments: dict[str, Any],
    ) -> Decision:
        """Make a proposal for the call and answer the client with it and its token. The
        proposal is kept only when all of this worked."""
        digest = _digest(params, arguments, self._config.token_param)
        issued = self._now()
        token = self._issue()
        shown = proposal(self._config, tool, arguments, beside=_beside(params))
        text = _held_text(shown, token, self._config.expires_s, self._config.token_param)
        answer = _result(_member(message, "id"), text)
        line = serialize(answer)
        self._serial += 1
        self._outstanding[self._serial] = _Entry(
            self._serial, token.encode("ascii"), tool, digest, issued
        )
        while len(self._outstanding) > MAX_OUTSTANDING:
            del self._outstanding[next(iter(self._outstanding))]
        return Decision("answer", answer, "held", None, tool, line)

    def _now(self) -> float:
        """The clock, which must give a finite number."""
        now = self._clock()
        if type(now) not in (int, float) or not math.isfinite(now):
            raise ValueError("the clock gave no finite number")
        return now

    def _issue(self) -> str:
        """A new token: 1 to 256 of `[A-Za-z0-9_-]`, not outstanding and not known as spent."""
        token = self._new_token()
        if type(token) is not str or _TOKEN.fullmatch(token) is None:
            raise ValueError("the token factory gave no usable token")
        spent = hashlib.sha256(token.encode("ascii")).digest() in self._spent
        if spent or self._find(token) is not None:
            raise ValueError("the token factory repeated a token")
        return token

    def _find(self, value: object) -> _Entry | None:
        """The outstanding proposal whose token `value` is, else None. Only an exact str can
        be a token; it is compared with every outstanding token, each in constant time."""
        if type(value) is not str:
            return None
        presented = value.encode("utf-8", "surrogatepass")
        found = None
        for entry in self._outstanding.values():
            if hmac.compare_digest(entry.token, presented):
                found = entry
        return found

    def _unknown_or_used(self, value: object) -> str:
        """The cause for a presented value that names no outstanding proposal."""
        if type(value) is str:
            presented = value.encode("utf-8", "surrogatepass")
            if hashlib.sha256(presented).digest() in self._spent:
                return "used"
        return "unknown_token"

    # The checks. Each returns True for what it lets pass, but for two: the first returns the
    # refusal a failure of the guard itself gets, and `_check_single_use` returns nothing,
    # because it refuses nothing: it is the step that spends. `_check_fold_cap`,
    # `_check_plain` and `_check_fold_known` are asked about one string, wherever a string out of
    # a message is compared with a name.

    def _check_exception_refuses(self, message: object) -> Decision:
        """The decision when the guard itself failed: the `internal` refusal, never a forward.

        Reading the id of a hostile message can fail too; the line is then dropped.
        """
        try:
            return self._refuse("internal", message)
        except Exception:
            self._dropped += 1
            return Decision("drop", None, "refused", "internal")

    def _check_ambiguous_line(self, message: object) -> bool:
        """The line is one a strict reader read: `BLANK`, or a value of a type JSON has.

        `AMBIGUOUS` and `OVERSIZE` are not, and neither is a subclass of a JSON type, which no
        parser produces.
        """
        if message is AMBIGUOUS or message is OVERSIZE:
            return False
        return message is BLANK or type(message) in _JSON_TYPES

    def _check_batch(self, batch: list[Any]) -> bool:
        """No element of the batch, at any depth of nested lists, is or may be a call: none is
        a dict with a look-alike of a top-level key or with a `method` that is or looks like
        `tools/call`, and none is a value of a type JSON does not have. A list that is met
        twice, as one that holds itself is, is not what a parser produces either."""
        stack = [batch]
        seen = {id(batch)}
        while stack:
            for item in stack.pop():
                if type(item) is list:
                    if id(item) in seen:
                        return False
                    seen.add(id(item))
                    stack.append(item)
                elif type(item) is dict:
                    if self._twin_key(
                        item, _MESSAGE_KEYS, _MESSAGE_FOLDED, self._looks_like_protocol
                    ):
                        return False
                    method = _member(item, "method")
                    if type(method) is str and self._looks_like_method(method):
                        return False
                    if method is not _ABSENT and type(method) not in _JSON_TYPES:
                        return False
                elif type(item) not in _JSON_SCALARS:
                    return False
        return True

    def _check_unsafe_keys(self, message: object) -> bool:
        """No object in the message or the batch, at any depth, has a key that changes objects
        (`changes_objects`)."""
        return not changes_objects(message)

    def _check_message(self, message: object) -> bool:
        """The value is clearly a message (`is_message`), or a batch that is not empty and of
        which every element at the top is one. A value of any other type is neither."""
        if type(message) is list:
            return bool(message) and all(is_message(item) for item in message)
        return is_message(message)

    def _check_version(self, message: object) -> bool:
        """The message, or each element at the top of the batch, has `jsonrpc` exactly "2.0"
        (`is_version_2`)."""
        if type(message) is list:
            return all(is_version_2(item) for item in message)
        return is_version_2(message)

    def _check_message_keys(self, message: object) -> bool:
        """Every key at the top of the message, or of each element of the batch, is one of the
        keys of its kind (`only_message_keys`)."""
        if type(message) is list:
            return all(only_message_keys(item) for item in message)
        return only_message_keys(message)

    def _check_call_id(self, message: dict[Any, Any]) -> bool:
        """The `tools/call` has an `id` that is exactly a str or exactly an int: not absent, and
        not null, a bool, a float, a list or a dict. Any str and any int pass, whether or not
        pairing accepts it (`vetlayer.record.id_kind`)."""
        value = _member(message, "id")
        return type(value) is str or type(value) is int

    def _check_lookalike_message_key(self, message: dict[Any, Any]) -> bool:
        """No top-level key looks like `jsonrpc`, `id`, `method` or `params` without being it."""
        return not self._twin_key(
            message, _MESSAGE_KEYS, _MESSAGE_FOLDED, self._looks_like_protocol
        )

    def _check_lookalike_method(self, method: object) -> bool:
        """The method does not look like `tools/call` without being it. A method of a type
        JSON does not have is taken for a look-alike."""
        if method is _ABSENT:
            return True
        if type(method) is str:
            return method == _CALL or not self._looks_like_method(method)
        return type(method) in _JSON_TYPES

    def _check_params_exact(self, params: object) -> bool:
        """`params` is there and is exactly a dict."""
        return type(params) is dict

    def _check_lookalike_params_key(self, params: object) -> bool:
        """No key of `params` looks like `name` or `arguments` without being it."""
        return type(params) is not dict or not self._twin_key(
            params, _PARAMS_KEYS, _PARAMS_FOLDED, self._looks_like_protocol
        )

    def _check_name_exact(self, params: object) -> bool:
        """`params` has a `name` that is exactly a str."""
        return type(params) is not dict or type(_member(params, "name")) is str

    def _check_arguments_exact(self, params: object) -> bool:
        """`arguments` is absent from `params` or is exactly a dict."""
        arguments = _member(params, "arguments")
        return arguments is _ABSENT or type(arguments) is dict

    def _check_lookalike_name(self, name: object) -> bool:
        """The name is a guarded one, or it is plain and does not look like one. Plain names
        are compared by `_fold_name`, which is wider than the fold of a key."""
        if type(name) is not str or name in self._config.tools:
            return True
        if not self._check_fold_cap(name) or not self._check_plain(name):
            return False
        return _fold_name(name) not in self._guarded_folded

    def _check_fold_cap(self, text: str) -> bool:
        """The string is short enough to be folded: at most MAX_FOLDED characters.

        A longer one is taken for a look-alike of whatever it is compared with and is never
        folded, so what the guard compares stays short whatever a client sends.
        """
        return _short(text)

    def _check_plain(self, text: str) -> bool:
        """Every character of the string is printable ASCII (`_plain`).

        Asked of the names of the protocol and of a tool name that is not exactly a guarded
        one. Another string is taken for a look-alike whatever it holds: a server may read a
        name the guard knows in it."""
        return _plain(text)

    def _check_fold_known(self, text: str) -> bool:
        """This Python's Unicode data knows every character of the string, an argument name.

        A string with another one is taken for a look-alike of whatever it is compared with: a
        server with a later version of Unicode may read a letter there."""
        return _known(text)

    def _check_cap(self) -> bool:
        """The session has forwarded fewer `tools/call` lines than its cap, or has no cap."""
        cap = self._config.max_calls
        return cap is None or self._forwarded_calls < cap

    def _check_single_use(self, entry: _Entry) -> None:
        """A token works once: the proposal whose token a message presented is spent. It
        leaves the outstanding ones, and the SHA-256 of its token joins the memory of spent
        tokens (at most MAX_SPENT, oldest out).

        This refuses nothing itself. It runs before anything about the message is decided,
        and it is what makes every later presentation of the token a refusal, whatever became
        of this one.
        """
        del self._outstanding[entry.serial]
        self._spent[hashlib.sha256(entry.token).digest()] = None
        while len(self._spent) > MAX_SPENT:
            del self._spent[next(iter(self._spent))]

    def _check_values_exact(self, message: object) -> bool:
        """Every value of the message, at any depth, is exactly a dict whose keys are exactly
        str, a list, a str, an int, a float, a bool or None, and no dict or list is met twice.

        A guarded call is read three times: shown, bound and written. A value of any other
        type, which no parser produces, could give each read something else, and so could a
        container that sits in two places. A value is judged by its type and is not read.
        """
        stack = [message]
        seen: set[int] = set()
        while stack:
            value = stack.pop()
            kind = type(value)
            if kind is dict or kind is list:
                if id(value) in seen:
                    return False
                seen.add(id(value))
                if kind is list:
                    stack.extend(value)
                    continue
                for key, item in value.items():
                    if type(key) is not str:
                        return False
                    stack.append(item)
            elif kind not in _JSON_SCALARS:
                return False
        return True

    def _check_lookalike_token_key(self, arguments: dict[Any, Any]) -> bool:
        """No argument of a call, guarded or not, looks like the token parameter without being
        it."""
        return not self._twin_key(
            arguments, (self._config.token_param,), self._token_folded, self._looks_like
        )

    def _check_readable_id(self, message: object) -> bool:
        """A guarded call has an id that pairing accepts, so its proposal can be paired with the
        confirmation and recorded; without one the call is refused, cause `call_id_range`."""
        return _readable_id(message)

    def _check_token_param_free(self, tool: str) -> bool:
        """The tool was not marked as having the token parameter among its own."""
        return tool not in self._taken

    def _check_token_present(self, value: object) -> bool:
        """The call carries the token parameter, whatever its value."""
        return value is not _ABSENT

    def _check_token_known(self, value: object, entry: _Entry | None) -> bool:
        """A presented value is the token of a proposal that was outstanding when the call
        arrived."""
        return value is _ABSENT or entry is not None

    def _check_tool_bound(self, entry: _Entry | None, tool: str) -> bool:
        """The proposal the token names was made for this tool."""
        return entry is None or entry.tool == tool

    def _check_arguments_bound(
        self, entry: _Entry | None, params: dict[str, Any], arguments: dict[str, Any]
    ) -> bool:
        """The proposal the token names was made for these arguments, the token aside, and
        for the same other keys of `params` with the same values, `_meta` aside."""
        if entry is None:
            return True
        digest = _digest(params, arguments, self._config.token_param)
        return hmac.compare_digest(entry.digest, digest)

    def _check_expiry(self, entry: _Entry | None) -> bool:
        """The proposal the token names is younger than `expires_s` on the clock. A clock that
        ran backwards confirms nothing."""
        if entry is None:
            return True
        return 0 <= self._now() - entry.issued < self._config.expires_s

    # Refusing

    def _refuse(self, cause: str, message: object, tool: str | None = None) -> Decision:
        """The refusal for `cause`, whatever the row: answered when `_answered_id` gives the id
        of the message and its `method` is exactly a str, else dropped. The answer is a tool
        result when the `method` is exactly `tools/call`, else a JSON-RPC error, with the id
        written back exactly as the client sent it, so the client does not wait. A message
        refused with cause `not_a_message` has no `method` that is a str, so it is always
        dropped."""
        request_id = _answered_id(message)
        method = _member(message, "method")
        if request_id is _ABSENT or type(method) is not str:
            return self._drop(cause, tool)
        form = _result if method == _CALL else _error
        answer = form(request_id, REFUSALS[cause])
        try:
            line = serialize(answer)
        except ValueError:
            return self._drop(cause, tool)
        return Decision("answer", answer, "refused", cause, tool, line)

    def _drop(self, cause: str, tool: str | None = None) -> Decision:
        self._dropped += 1
        return Decision("drop", None, "refused", cause, tool)
