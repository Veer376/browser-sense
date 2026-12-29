# What the person sees

## The cursor

One black arrow with a white rim. It has no face and nothing attached to it. It is alive because it moves.

| It | when |
|---|---|
| presses down, and light runs through it from tip to tail | the agent clicks |
| leans into the turn | it moves to another place |
| shimmers | the agent types, reads or hovers |
| hovers, with a slow glimmer | the agent is listening to the page |
| hops, and light runs through it | it heard something |
| wags its tail | a command failed |

| File | What it holds |
|---|---|
| `cursor.cjs` | The shape and its light |
| `motion.cjs` | The movements, as CSS. People who prefer reduced motion get a still cursor. |
| `behaviour.cjs` | Which movement plays when |
| `../pw-action-visuals.cjs` | Puts it into Playwright CLI. If that fails, the browser works without a cursor. |

It never shows what is typed, and screenshots are taken without it. `PW_ACTION_VISUALS=0` turns it off.

The cursor is also the project's mark. After changing it, run `node scripts/brand.cjs` in the repository: it redraws the website's cursor and all icons.

## The light and the chat

A gold light around the page says that an agent works in it. The button in the corner opens a chat where the person writes to the agent. It is the cursor in a speech bubble, and it counts the answers that nobody has seen yet. One tick means sent, two mean read.

| The light | when |
|---|---|
| brightens for a second | the agent clicks or types |
| is steady | the agent works, or listens |
| dims | there was no command for three minutes |
| goes out | the agent closed its session, or its process is gone |

| File | What it holds |
|---|---|
| `guide.cjs` | The light and the chat. This part runs inside web pages, in a JavaScript world of its own. What is said is in a document of its own, inside a frame that the page cannot reach: a page can search and select everything in its own document, closed roots included. |
| `../pw-guide.cjs` | Puts them into Playwright CLI, and keeps the mailbox. If that fails, the browser works without them. |
| `../pw_notes.py` | The agent's side of the mailbox: `pw notes`, `pw say`, and the rule that the person goes first. |

The card with the agent's own buttons (`pw card`) is in a second frame of the same kind, next to something on the page. A press on it counts only when it comes from a person, and when the card has been there and has not moved for a moment.

It is only there when someone can see the window, and never in screenshots or videos. The person and the agent share one keyboard and one mouse, and the person goes first: right before each click and key, the agent's command asks whether they are writing, and stops if they are. When the agent has to click something under the chat, the chat opens at that one point. Everywhere else it stays closed, so a press of the person's never lands on the page behind it. `PW_GUIDE=0` turns it off.
