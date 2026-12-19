# Claude chats on the timeline

How the `claude` module turns Claude Code chat transcripts into hint entries
on their own timeline row. It shows the moments the person wrote a message, not
how long the agents worked, as one line of short blocks that never overlap.
Nothing is billed and no transcript text leaves the machine.

```mermaid
flowchart TD
    A[Fetch claude row for a date range] --> B[Read transcripts, one day wider on both sides]
    B --> W{Written to since the range start?}
    W -- No --> X1[Skip file]
    W -- Yes --> HI[Pick hint: first real prompt]
    HI --> F{Chat folder inside a client folder?}
    F -- No --> H{INCLUDE_UNGROUPED on?}
    H -- No --> X2[Skip chat]
    H -- Yes --> P
    F -- Yes --> P{Did the person write this message?}
    P -- No --> X3[Skip message]
    P -- Yes --> M[Put messages of all chats in one time order]
    M --> S{Same client, under IDLE since last, block under MAX_DURATION?}
    S -- Yes --> J[Join to the block]
    S -- No --> N[Start a new block]
    J --> E[Block ends TAIL after its last message, or where the next block starts]
    N --> E
    E --> R{Block starts inside the asked range?}
    R -- No --> X4[Leave out]
    R -- Yes --> L[Shown on the claude row]

    class A,B,HI teal
    class W,F,H,P,S,R amber
    class M,J,N,E blue
    class L green
    class X1,X2,X3,X4 rose
```

## Colours
- **teal**: reading the transcripts
- **amber**: a choice the module makes
- **blue**: building the blocks
- **green**: what the timeline shows
- **rose**: left out

## Boxes
- **Read transcripts, one day wider on both sides**: so a block has the same start however the range is cut. A refetch replaces stored blocks that start inside its range. Folders come from `CLAUDE.global.DIR`, default `~/.claude*/projects`.
- **Written to since the range start?**: a file last changed before the (widened) range holds nothing in it.
- **Pick hint: first real prompt**: `chat_hint`; an AgentDeck brief shortens to "Work for owner/repo#n".
- **Chat folder inside a client folder?**: `group_for_cwd` and `group_dirs` in `tracklater/timemodules/claude.py`; a group's folders are its `CLAUDE.<group>.DIRS`, or its `GIT.<group>.REPOS`. The closest folder wins.
- **INCLUDE_UNGROUPED on?**: off by default, so side-project chats stay off the row.
- **Did the person write this message?**: typed messages, messages sent while the agent worked, and question box answers count. Messages AgentDeck sends by itself (briefs, wake-ons, review events, relays from other chats), tool results, summaries and subagent lines do not. Words AgentDeck wraps in a note of its own are unwrapped (`unwrap`).
- **Same client, under IDLE since last, block under MAX_DURATION?**: `IDLE` 300 seconds, `MAX_DURATION` 1800 seconds. A message in the same second as the block start joins it whatever the client, so no block is empty.
- **Block ends TAIL after its last message, or where the next block starts**: `TAIL` 120 seconds; also never past `MAX_DURATION`.

## Used by the fill
The Codex fill (`gather_signal` in `tracklater/ai_local_codex.py`) builds a day's `WORK SESSIONS` from the grouped blocks on this row plus window activity, bridged 30 min. Commits then only pick the client and title. A day with no blocks falls back to activity plus commits.
