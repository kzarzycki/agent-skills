---
name: bold-spike
description: "Run a time-boxed, high-effort research-and-prototype spike on a platform idea: wide open-source scouting, a cross-family peer that debates the lead's worker directly, an overlap and conflict matrix against the existing stack, a live prototype on real data on the owner's private network, a visual report and a use-case catalogue, ending in pilot, adopt or pass."
when_to_use: "The owner asks for a spike, a bold spike, 'research and prototype X', or 'should we adopt X' for a system that would sit beside the stack they already run. Plain fact-finding is deep-research's; a throwaway to settle one design question is prototype's."
---

# Bold spike

A spike answers "should we adopt this, and what would it give us?" with something the owner
can open and use, not only read. It costs real effort on purpose: a cheap spike that misses
the best option, or shows a toy, costs more than the tokens it saved.

Read [references/brief-template.md](references/brief-template.md) when launching a spike: it
is the one-message brief an owner or coordinator fills in. Read
[references/checklist.md](references/checklist.md) before reporting: the lead walks it and
reports each line as met or not, with the evidence.

## Roles

- **Lead**: owns the brief, starts the threads, runs the overlap matrix and the report, and
  reports to whoever started it.
- **Architect worker**: the lead's own family. Researches, builds the prototype, debates.
- **Cross-family peer**: the other model family at its highest effort. Explores on its own,
  stress-tests the idea and the prototype, adds what is missing, debates.

### Nested sessions

Every session of the spike (the lead, the worker and the peer) is nested in the chat that
started it, never top-level, so the owner finds the whole spike under that chat and their
sidebar stays clean. Start each through `orchestrating-agents` without `--top-level` and
without another project. With Omnigent that is a host-placed session whose parent is the
caller (`sys_session_create` with `placement: "host"` and no other `project_name`), which
`omnigent-agents`' `start` does by default; use `start`, since it also sets the brief,
permission mode and report path.

## Steps

### 1. Scope wide, then decide

Candidates in the brief are a starting point, never a limit. Say so in every thread's brief.
Look at community projects, maintained open source, forums and chat channels, vendor
offerings and published industry practice. Use `deep-research` for sourced desk research
where it is installed. Record each option looked at, kept or dropped, with one line why.

### 2. Adopt before you build

Prefer a maintained open-source foundation to building from scratch. Before installing
anything, check it with `audit-third-party-software`, or by hand: maintainers, licence,
recent commits and releases, open security issues, what its install scripts run. Never pipe a
download into a shell. Install only into a scratch directory that nothing ships from.

### 3. Cross-family peer and direct debate

Start the peer as a second, independent thread from the other model family, at its highest
effort. Its brief says: explore freely, expand the idea, stress-test the spike, add missing
features, and treat the lead's candidates as a starting point. Its model comes from the
setup's agent config; the brief names the harness and effort.

The worker and the peer then debate each other directly, peer to peer, through the runner's
session-to-session message (Omnigent: `sys_session_message`), over several rounds. Not a
one-off review, and never relayed by the lead, since a relay costs a lead turn per message and
filters what each side hears. Each brief carries:

- the other thread's session id;
- the round protocol: each round, state your position and evidence, answer the other side's
  last points one by one, and mark each as agreed, disputed or new;
- the round cap (default 4) and the stop rule: stop early when a round adds nothing new;
- where to write the debate log (one file per side, one section per round).

The lead reads the logs at the end, and steps in only when a thread stalls or the debate
leaves the brief's scope.

### 4. Overlap and conflict matrix

For each job that both the candidate and the existing stack claim (for example, both offer a
tool gateway, both keep an agent catalogue, both store sessions), write one row: the job,
the candidate's version, the stack's version, the conflict, and a recommended resolution:
which side owns the job, and why. A job only one side does is not a row.

### 5. Live prototype on real data

- Wire it to the stack's real data and primitives, read-only, not to sample fixtures.
- Show at least one thing the combination does that neither side does alone, and name it.
- Strip boilerplate widgets and demo plugins the scaffold ships, since one broken widget
  makes the whole prototype look broken.
- Check it end to end with a headless browser (`browsing`): every page the report links
  loads without an error.
- Expose it on the owner's private network so they can try it from anywhere on their VPN,
  for example `tailscale serve --bg --https=<port> http://127.0.0.1:<port>`. Bind the app to
  localhost and let the private-network proxy carry it, never a public address.
- Keep it running until the owner has seen it, and report how to stop it.

### 6. Visual report

Less to read, more to see. Write one HTML page (`communicating-in-html` where installed),
served beside the prototype, with:

- an architecture diagram of the candidate inside the existing stack;
- a flowchart of the main user journey;
- the overlap and conflict matrix, and an options-looked-at table;
- the debate's outcome: what both sides agreed, and what stays disputed;
- screenshots of the prototype, each linking to the live page.

Beside it, a short Markdown report ending in one recommendation, **pilot**, **adopt** or
**pass**, with what it would cost and what would change the answer.

### 7. Use-case catalogue

One section, in the HTML report, listing concrete scenarios for users and for the
organisation. Each one gives who, when, how they use it, and the pain or gap it removes
today. A scenario the prototype shows links to it.

## Reporting

End with the checklist walked, the report and prototype links, the recommendation, the
debate logs' paths, and what is left running.
