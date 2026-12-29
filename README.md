<p align="center"><img src="skills/browser-sense/assets/icon.svg" width="84" alt=""></p>

<h1 align="center">browser-sense</h1>

<p align="center">Give your agent ears. Stop telling it “done”.</p>

<p align="center">
  <a href="https://veer376.github.io/browser-sense/#film"><img src="website/media/short.gif" width="400" alt="Before: you sign up on a page, and then you tell your agent &quot;Done, I signed up&quot;. Now: you sign up, and your agent is already back at work."></a>
  <a href="#how-the-buttons-work"><img src="website/media/card.gif" width="400" alt="Before: your agent writes a mail and asks in the chat, and you go back there to answer. Now: its own buttons appear next to the mail. You press Shorter, then Send it, and your agent sends the mail."></a>
</p>
<p align="center"><sub>Left: it hears you sign up (<a href="https://veer376.github.io/browser-sense/#film">watch the whole film</a>). Right: it asks you with its own buttons.</sub></p>

browser-sense is a free, open-source browser skill for Claude Code, Codex and Antigravity, on Mac, Windows and Linux. You paste one prompt, and your agent gets a real Chrome it can use. When it needs you to sign in to a website, just sign in: the page changes, your agent notices, and it carries on. When it needs a decision, it puts its own buttons into the page, and you press one.

- **Ears.** It hears when something on the page changes, and then acts. In Claude Code and Antigravity it sleeps until that happens.
- **Its own buttons.** "Send it", "Shorter", "Undo": your agent puts them right next to the thing they are about. You press one, and it does the rest.
- **You can step in.** Write to it in a small chat in the page, and it reads that before its next click.
- **Hands and eyes.** It clicks, types, fills in forms and uploads files. It takes screenshots, records video, and [sees motion](skills/browser-sense/references/seeing.md) as one picture of several frames.

## Set it up

Paste this into Claude Code, Codex or Antigravity:

```text
Install the browser-sense skill for yourself and set it up with me. Run this outside your sandbox:
npx -y skills add Veer376/browser-sense -g -y
Then follow ~/.agents/skills/browser-sense/references/setup.md
Keep it short: show me only its step cards, one at a time.
```

It takes about three minutes:

1. Your agent installs what is missing and tests everything.
2. You add Microsoft's [Playwright Extension](https://chromewebstore.google.com/detail/playwright-extension/mmlmfjhmonkocbjadbfplnigmagldckm) to your Chrome and copy its token. Your agent opens the page for you, and notices when you have copied it.
3. A page opens in your browser. Say hello there, and your agent wakes up and answers.

You need Google Chrome, Node.js 20 or newer and Python 3.9 or newer. If something is missing, your agent will tell you. Once a day your agent checks for a new release and asks before it installs one. Copies older than 1.0.10 cannot do that yet, so run the `npx` line once more. Windows and Linux are new: every change is tested on both, but I work on a Mac myself, so [tell me](https://github.com/Veer376/browser-sense/issues) if something is off there.

## Things to ask for

- "Open the sign-up page. I sign up, and you carry on from there."
- "Answer Maya's mail. Ask me with buttons before you send it."
- "Watch this page and tell me when the build finishes."
- "Listen to this chat. When I write there, do what I ask and answer in the chat."
- "Go through the checkout on a phone-sized screen and tell me what looks wrong."

## Guides

- [How to use your own signed-in Chrome with Claude Code and the Playwright Extension](https://veer376.github.io/browser-sense/guides/playwright-extension-claude-code/)
- [How to make Claude Code wait while you sign in to a website](https://veer376.github.io/browser-sense/guides/manual-login-and-resume/)
- [How to make Claude Code wait for a webpage to change, without polling](https://veer376.github.io/browser-sense/guides/claude-code-watch-webpage/)

All three show ways to do it without browser-sense too.

## How the ears work

Agents usually wait by looking again and again, and every look costs tokens. browser-sense puts a small listener inside the page instead.

```bash
pw listen start '#messages' --name inbox --on added
pw listen next inbox --timeout 30m
```

`listen next` stays quiet until something changes. Then it prints what changed and exits. That wakes Claude Code and Antigravity up, so they can sleep in the meantime. In Codex the command waits until there is news. Changes that happen while your agent is busy wait in line, and your agent's own clicks do not count. The page has to stay open, and your computer awake.

Some pages change only when you reload them. With `--reload 5m` that happens for you, and your agent wakes up only if something is different. [How listening works](skills/browser-sense/references/listening.md)

## How the buttons work

Your agent has written a mail. Should it go out? It asks right next to the mail, with buttons it made for this moment:

```bash
pw card draft --at '#compose' --text "Your answer to Maya is ready." \
  --button "Send it" --button "Shorter" --input "Or tell me what to change"
pw listen next --timeout 1h
```

You press one, or write what you want instead. `listen next` hears it, and your agent does what the button says. Then it can change the buttons: after "Shorter" come "Send it" and "Undo".

The button itself does nothing on the website, it only tells your agent. The website can neither read your agent's buttons nor press them. [How buttons work](skills/browser-sense/references/cli.md#your-own-buttons)

## Step in while it works

The page your agent works in has a gold light around it and a small button in the corner. Press it and write. Your note comes first: the click your agent was about to make does not happen, and it decides again.

One tick means sent, two mean your agent has read it. It can answer you there, too, or ask you something. [How notes work](skills/browser-sense/references/cli.md#notes-from-the-person)

## Your logins

The Playwright Extension lets your agent open tabs in your own Chrome, where you are already signed in. An agent that works there acts as you, so tell it what it may send, buy or delete. It works only in its own tabs, but it could read the sign-in cookies of that whole Chrome profile, and whoever has such a cookie is signed in as you. A second Chrome profile, signed in only to what your agent needs, keeps your other accounts out of reach.

Would you rather keep it out? Say "skip" during setup. Your agent then uses a separate browser that knows none of your logins, or one that remembers only the sites you sign in to there. `pw unpair` takes you back to that at any time. [Both ways explained](skills/browser-sense/references/logins.md)

## What it puts on your computer

| What | Where | Size |
|---|---|---|
| The skill | `~/.agents/skills/browser-sense`, linked into `~/.claude/skills` | under 1 MB |
| The command `pw` | `~/.local/bin/pw` | a link, or a small program on Windows |
| Microsoft's Playwright CLI | `~/.local/share/browser-sense` | about 20 MB |
| Pillow, which puts several frames into one picture | `~/.local/share/browser-sense` | about 20 MB |
| Playwright's video encoder | Playwright's cache folder | about 3 MB |

No admin rights, no background service, no account. browser-sense sends nothing about you or your pages. Once a day it asks GitHub for its newest release and what is new in it, and `pw update --off` stops that. What your agent looks at goes to the company behind it, such as Anthropic or OpenAI, like everything else it reads. The `skills` installer counts installs anonymously; put `DISABLE_TELEMETRY=1` in front of its command if you prefer not to be counted. [How to remove it all](skills/browser-sense/references/setup.md#remove-it)

## Is this not just Playwright?

It is built on [Playwright CLI](https://github.com/microsoft/playwright-cli) from Microsoft, and nearly all of its commands still work through `pw`. The few that reach into other sessions or steal your window's focus are switched off. browser-sense adds the parts that were missing when I used it every day:

- one prompt instead of a setup guide, with a test that proves it works
- listening for changes
- buttons your agent makes itself, next to the thing they are about
- a chat in the page where you can step in
- a few seconds of motion as one picture
- a separate session for each conversation, so two agents do not fight over one browser
- a cursor you can follow: light runs through it on every click, and it wags its tail when something fails

How it differs from what you may already have:

| | How it waits |
|---|---|
| [agent-browser](https://agent-browser.dev/commands#wait), [Playwright MCP](https://github.com/microsoft/playwright-mcp) | For something you name first, such as a text. browser-sense also tells your agent about things nobody named. |
| [Claude in Chrome](https://code.claude.com/docs/en/chrome) | It works in your own Chrome too. Its page says nothing about waiting for a change. |
| [Monitor](https://code.claude.com/docs/en/tools-reference) in Claude Code | It watches logs, files, scripts and sockets, up to 30 minutes at a time. For a web page, Claude has to write a script for it first. |
| [Channels](https://code.claude.com/docs/en/channels) in Claude Code | They bring in messages from Telegram, Discord and iMessage. browser-sense hears any page, without a plugin for it. |

## Help and ideas

Tell me [what you did with it](https://github.com/Veer376/browser-sense/issues/new?template=what_you_did.yml), [what broke](https://github.com/Veer376/browser-sense/issues/new?template=bug_report.yml), or [what is missing](https://github.com/Veer376/browser-sense/issues/new?template=idea.yml). [CONTRIBUTING.md](CONTRIBUTING.md) explains how to run the tests.

## Credits

Made by [Veer376](https://github.com/Veer376). It runs Playwright CLI by Microsoft and began as a copy of the `playwright` skill in [openai/skills](https://github.com/openai/skills). Details are in [NOTICE](NOTICE). It is an independent project, not an official product of Microsoft, Google, OpenAI or Anthropic.

[Apache License 2.0](LICENSE)

<br>

<p align="center">
  <a href="https://veer376.github.io/browser-sense/harbor/"><img src="https://portfolio-aryaveer.vercel.app/harbor.svg" width="100%" alt="A lighthouse at dusk. Every boat with a golden sail is a star on GitHub, and one more is still waiting in the dark."></a>
</p>
<p align="center">Every boat is a star on GitHub. The next one is still out there in the dark.<br><b>Show it the way: the star button is at the top of this page.</b><br>Click the harbor to steer the light yourself.</p>
