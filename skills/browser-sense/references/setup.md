# Set up browser-sense

This page is for the coding agent doing the setup. The person asked for this, so do the steps without asking about each one. Stop only where a step says **ask**.

There are four steps, and the setup is finished after the fourth:

1. [Run setup](#1-run-setup)
2. [Connect their Chrome](#2-connect-their-chrome)
3. [Say hello in the browser, together](#3-say-hello-in-the-browser-together)
4. [Finish](#4-finish)

## What the person sees

**The person sees the cards on this page, and nothing else.** People skip long text, and then they miss the one thing they had to do.

- Show each card when its step begins, in the language they write in. Keep its look: the circles, one short line per action, and 👉 in front of what they do.
- Between two cards, write nothing else. No commands, paths, versions or log lines, and not what you are about to do or have just checked.
- Something went wrong? If you can fix it, fix it and say so in one line. If you need them, show one card: ⚠️ what happened in one line, 👉 what they do in one line.
- They ask a question? Answer it in one or two lines, then show the card again.

Show this card before the first command:

> **● ○ ○  Step 1 of 3 · Installing**
>
> 👉 **Nothing to do.** It takes about a minute.
>
> - I'm adding Microsoft's browser tool to your own folders. No admin rights.
> - If you are asked whether I may run `pw`, you can choose *don't ask again*.

## 1. Run setup

```bash
python3 ~/.agents/skills/browser-sense/scripts/pw.py setup
```

On Windows:

```bash
python "$HOME/.agents/skills/browser-sense/scripts/pw.py" setup
```

If the skill is installed somewhere else, for example as a Claude Code plugin, run the `scripts/pw.py` that belongs to the folder this page is in.

- It takes under a minute on a normal connection. Allow 5 minutes for the first run.
- In Codex and Antigravity, run it outside the sandbox, like every `pw` command after it. In Codex you request escalated permissions, in Antigravity you set `BypassSandbox` to true.
- It downloads Microsoft's Playwright CLI and its small video encoder, puts Pillow in a private Python folder, and adds the command `pw` to `~/.local/bin`. It needs no admin rights and changes nothing else. Then it tests everything in a separate browser that closes itself. To see for yourself before you run it, read [scripts/pw_setup.py](../scripts/pw_setup.py).

Every line should start with ✓. If a line starts with ✗, it says what to do. **Ask** before you install Node.js or Google Chrome for the person, then run setup again. It keeps what already works.

The commands below use `~/.local/bin/pw`, which works even when `pw` alone is not found. If setup printed a different command, use that one.

## 2. Connect their Chrome

Microsoft's free **Playwright Extension** lets you open tabs in the person's own Chrome, where they are already signed in. Do not skip this step yourself; only the person can. If setup said their Chrome is already paired, go on to step 3.

Show this card **before** you run the command, because they may not see what it prints:

> **● ● ○  Step 2 of 3 · Your Chrome**
>
> 👉 **A page is opening in your Chrome. Do the two steps on it.** Then I can use the sites you are signed in to.
>
> ⚠️ I work only in my own tabs, but I could read the sign-in cookies of this whole Chrome profile. Whoever has such a cookie is signed in as you.
>
> This is only for websites. It doesn't change what I may do on your computer. `pw unpair` undoes it.
>
> Don't want this? Say **skip**. I'll use a separate browser without your logins.

Then run this. It opens a page with the two steps: add the extension, copy its token. It opens the page with the token by itself, waits until the token is copied, and saves it:

```bash
~/.local/bin/pw pair --install
```

It waits up to 10 minutes. Run it as a background command if your harness wakes you when a background command exits (Claude Code and Antigravity do). Otherwise run it in the foreground with a `--timeout` your harness allows, and run it again if it says `No token was copied in time`.

- **It ends with exit code 0:** their Chrome is connected, and `pw doctor` calls it "your own Chrome". Go on to step 3.
- **They say "skip":** stop the command and go on to step 3. Everything works in a separate browser too. [logins.md](logins.md) says how to use logins there, and how to connect their Chrome later.

## 3. Say hello in the browser, together

Open this page. It says that you control it, and points at the box where they write to you. The same box is on every page you work in.

```bash
~/.local/bin/pw open --headed https://veer376.github.io/browser-sense/setup/
```

Show this card:

> **● ● ●  Step 3 of 3 · Say hello**
>
> 👉 **Say hi in the box at the bottom right of the page that just opened.** I'll hear it.

Then wait, in the background or in the foreground as in step 2:

```bash
~/.local/bin/pw listen next --timeout 5m
```

When it prints `"status": "note"`, their words are in `notes`. Press the arrow on the page, which turns on the light, and answer in one short sentence of your own:

```bash
~/.local/bin/pw click '#mark'
~/.local/bin/pw say "Your answer"
```

People often write back, so listen once more: `~/.local/bin/pw listen next --timeout 45s`. When a wait prints `"status": "timeout"`, say that it works and go on to step 4.

## 4. Finish

```bash
~/.local/bin/pw close
```

Then show the last card. Name the browser it uses from now on: "your own Chrome" or "a separate browser". Leave out the 📎 line for a separate browser, which can upload files already.

> **✅ Ready. I now use your own Chrome.**
>
> - 🟡 **Gold light** around a page: I'm working there
> - 💬 **Button in the corner:** write to me while I work
> - 📎 **Want me to upload files too?** Open `chrome://extensions/?id=mmlmfjhmonkocbjadbfplnigmagldckm` in a new tab and switch on **Allow access to file URLs**
>
> 👉 **Try this:** "Open my site on a phone-sized screen and record the checkout"
>
> ⭐ Useful? [A star](https://github.com/Veer376/browser-sense) helps other people find it.
>
> **Should another coding agent on this computer get it too?** Tell me which one.

Do not star it for them. If they name other agents, add only those:

```bash
npx -y skills add Veer376/browser-sense -g -y -a claude-code -a codex -a antigravity -a antigravity-cli -a cursor
```

Leave out the names they did not ask for. For an agent that is not in this line, use its name from [the installer's list](https://github.com/vercel-labs/skills/blob/main/docs/agents.md). The setup above counts for all of them, so they can start right away.

## If something goes wrong

| What you see | What to do |
|---|---|
| `inside its sandbox`, `has no access to`, or `Chrome ended right after it started` | Run the same command outside the sandbox. If you are not allowed to ask for that, only the person can help: show them a card: ⚠️ I may not start Chrome from inside my sandbox. 👉 Allow me to run commands outside it. |
| `Node.js is missing` or `too old` | **Ask**, then install Node.js 20 or newer (nodejs.org, `brew install node`, or on Windows `winget install OpenJS.NodeJS.LTS`). |
| `Google Chrome is missing` | **Ask** the person to install it from google.com/chrome. |
| On a Mac, `python3` opens a window about developer tools | The person clicks Install there and waits for it to finish. |
| On Windows, `python` is not found or opens the Microsoft Store | **Ask**, then run `winget install Python.Python.3.13` and use a new terminal. |
| On Linux, the clipboard cannot be read | `pw` tries installed readers in order (`wl-paste`, `xclip`, `xsel`) until one succeeds, even if the clipboard is empty. If all fail, check the desktop session. If none is installed, **ask**, then install `xclip`, or `wl-clipboard` on Wayland. |
| A warning at Contact sheets or Video | Everything else works. Run setup again later to add it. |
| `Chrome did not connect within 60s` | The extension is not in the Chrome profile they used last. They click into a window of the profile that has it, and you run `pw open` again. |
| `Not allowed` at an upload | The person has not switched on "Allow access to file URLs" for the extension. Show them the card that `pw upload` printed: [Uploads](cli.md#uploads). |
| ✗ at Browser | The line says why. `pw diagnose --failures` says more. Fix it and run setup again: until its test passes, `pw doctor` says "Not ready". |
| `pw: command not found` | Use `~/.local/bin/pw`. |

## Remove it

```bash
npx -y skills remove browser-sense -g -y
rm ~/.local/bin/pw
rm -r ~/.local/share/browser-sense
rm -r ~/.local/state/pw-adapter
```

If it came as a Claude Code plugin, `claude plugin uninstall browser-sense` replaces the first line.

If `pw` belonged to another program, setup named the command `browser-sense`: remove `~/.local/bin/browser-sense` and leave `pw` alone.

On Windows the command is `~/.local/bin/pw.exe`. Playwright's video encoder, about 3 MB, is in a folder that other tools may share: `~/Library/Caches/ms-playwright`, on Windows `~/AppData/Local/ms-playwright`, on Linux `~/.cache/ms-playwright`.

`pw unpair` first, if their own Chrome was connected. The person removes the Playwright Extension in Chrome themselves, at `chrome://extensions`.
