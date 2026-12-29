<p align="center"><a href="https://veer376.github.io/browser-sense/"><img src=".github/readme/hero.webp" width="100%" alt="browser-sense. Give your agent ears."></a></p>

<p align="center">A free browser skill for Claude Code, Codex and Antigravity.<br><b>Sign in, or press a button. Your agent notices and carries on.</b></p>

<p align="center"><a href="https://veer376.github.io/browser-sense/">Website</a> &nbsp;·&nbsp; <a href="#set-it-up">Set it up</a> &nbsp;·&nbsp; <a href="https://github.com/Veer376/browser-sense/releases/latest">What's new</a></p>

<table align="left"><tr><td width="415">

https://github.com/user-attachments/assets/b8dd9565-1ee1-4df8-97dc-49b90fd2f7e4

<sub><b>It hears you sign up.</b> <a href="https://veer376.github.io/browser-sense/#film">Watch it on the website</a></sub>

</td></tr></table>

<table align="left"><tr><td width="415">

https://github.com/user-attachments/assets/356b1be7-fa2c-4531-8a5d-96ef8671fc04

<sub><b>It asks you with its own buttons.</b> <a href="https://veer376.github.io/browser-sense/#buttons">Watch it on the website</a></sub>

</td></tr></table>

<br clear="all">

## Set it up

Paste this into your agent. It takes about three minutes.

```text
Install the browser-sense skill for yourself and set it up with me. Run this outside your sandbox:
npx -y skills add Veer376/browser-sense -g -y
Then follow ~/.agents/skills/browser-sense/references/setup.md
Keep it short: show me only its step cards, one at a time.
```

You need Google Chrome, Node.js 20 and Python 3.9, or newer. It runs on Mac, Windows and Linux.

## What it does

<picture>
  <source media="(max-width: 640px)" srcset=".github/readme/three-phone.webp">
  <img src=".github/readme/three.webp" width="100%" alt="It hears you: sign in, or just finish, and it notices and carries on. It asks with buttons, right where you are looking. You can step in: write to it in the page, and it reads that first.">
</picture>

And the usual: it clicks, types, fills in forms, uploads files, takes screenshots and records video. [Every command](skills/browser-sense/references/cli.md)

## Try asking

- "Open the sign-up page. I sign up, and you carry on from there."
- "Answer Maya's email. Ask me with buttons before you send it."
- "Watch this page and tell me when the build finishes."

Guides: [watch a page behind a login](https://veer376.github.io/browser-sense/guides/watch-a-page-behind-a-login/) &nbsp;·&nbsp; [fill in a web form](https://veer376.github.io/browser-sense/guides/fill-in-web-forms/) &nbsp;·&nbsp; [your own signed-in Chrome](https://veer376.github.io/browser-sense/guides/playwright-extension-claude-code/) &nbsp;·&nbsp; [wait while you sign in](https://veer376.github.io/browser-sense/guides/manual-login-and-resume/) &nbsp;·&nbsp; [wait for a page to change](https://veer376.github.io/browser-sense/guides/claude-code-watch-webpage/)

## Good to know

- **Your logins.** With Microsoft's [Playwright Extension](https://chromewebstore.google.com/detail/playwright-extension/mmlmfjhmonkocbjadbfplnigmagldckm), your agent works in your own Chrome, only in its own tabs. But it could read the sign-in cookies of that whole Chrome profile, and whoever has such a cookie is signed in as you. Say "skip" during setup to keep it out, or [give it a profile of its own](skills/browser-sense/references/logins.md).
- **Your data.** browser-sense sends nothing about you or your pages. What your agent looks at goes to the company behind it, such as Anthropic or OpenAI. [More about security](SECURITY.md)
- **Waiting.** Claude Code and Antigravity sleep until something happens, so waiting costs no tokens. In Codex, the command waits. Keep the page open and the computer awake.
- **Windows and Linux.** Every change is tested on both, but I work on a Mac. [Tell me](https://github.com/Veer376/browser-sense/issues/new?template=bug_report.yml) if something is off.

<details>
<summary><b>How is it different from Playwright, Claude in Chrome and others?</b></summary>
<br>

It is built on Microsoft's [Playwright CLI](https://github.com/microsoft/playwright-cli), and nearly all of its commands still work. browser-sense adds the setup, the waiting, the buttons, the chat in the page, and a separate session for each conversation. It began as a copy of the `playwright` skill in [openai/skills](https://github.com/openai/skills).

| | How it waits |
|---|---|
| [agent-browser](https://agent-browser.dev/commands#wait), [Playwright MCP](https://github.com/microsoft/playwright-mcp) | For something you name first, such as a text. browser-sense also notices things nobody named. |
| [Claude in Chrome](https://code.claude.com/docs/en/chrome) | It works in your own Chrome too. Its page says nothing about waiting for a change. |
| [Monitor](https://code.claude.com/docs/en/tools-reference) in Claude Code | It watches logs, files, scripts and sockets. For a web page, Claude has to write a script first. |
| [Channels](https://code.claude.com/docs/en/channels) in Claude Code | They bring in messages from Telegram, Discord and iMessage. browser-sense hears any page. |

</details>

<details>
<summary><b>What does it put on my computer?</b></summary>
<br>

| What | Where | Size |
|---|---|---|
| The skill | `~/.agents/skills/browser-sense`, linked into `~/.claude/skills` | under 1 MB |
| The command `pw` | `~/.local/bin/pw` | a link, or a small program on Windows |
| Microsoft's Playwright CLI, and Pillow for pictures | `~/.local/share/browser-sense` | about 40 MB |
| Playwright's video encoder | Playwright's cache folder | about 3 MB |

No admin rights, no background service, no account. Once a day it asks GitHub for its newest release, and `pw update --off` stops that. The `skills` installer counts installs anonymously, unless you put `DISABLE_TELEMETRY=1` in front of its command. [How to remove it all](skills/browser-sense/references/setup.md#remove-it)

</details>

## Join in

[Take a job](https://github.com/Veer376/browser-sense/issues?q=is%3Aopen+label%3A%22help+wanted%22+no%3Aassignee) &nbsp;·&nbsp; [Vote on ideas](https://github.com/Veer376/browser-sense/discussions/categories/ideas) &nbsp;·&nbsp; [Show what you did with it](https://github.com/Veer376/browser-sense/issues/new?template=what_you_did.yml) &nbsp;·&nbsp; [How to contribute](CONTRIBUTING.md)

<br>

<p align="center">
  <a href="https://veer376.github.io/browser-sense/harbor/"><img src="https://portfolio-aryaveer.vercel.app/harbor.svg" width="100%" alt="A lighthouse at dusk. Every boat with a golden sail is a star on GitHub, and one more is still waiting in the dark."></a>
</p>
<p align="center"><b>Every boat is a star on GitHub. The next one is still out there in the dark.</b></p>

<p align="center"><sub>Made by <a href="https://github.com/Veer376">Veer376</a> · <a href="LICENSE">Apache 2.0</a> · <a href="NOTICE">Credits</a> · Not an official product of Microsoft, Google, OpenAI or Anthropic</sub></p>
