# Commands

`pw` is a thin layer over [Playwright CLI](https://github.com/microsoft/playwright-cli) from Microsoft. It picks the browser, gives each conversation its own session, keeps files private and adds the commands in the first table. Everything else goes to Playwright CLI unchanged: `pw upstream --help` lists it all, `pw upstream --help <command>` explains one.

## Added by this skill

| Command | What it does |
|---|---|
| `pw setup [--json]` | Installs what is missing, then tests everything. Safe to repeat. |
| `pw doctor [--json]` | Checks the installation without changing anything. Says whether setup is done, how to call `pw` here, and which browser is in use. |
| `pw update` | Installs the newest release, after the person said yes. See [New releases](#new-releases). |
| `pw replace <target> <text> [--submit]` | Clears a field, types, and checks the field really holds the text. `--submit` presses Enter. Better than `fill` for fields that format what you type. Refuses `date`, `time`, `datetime-local`, `month` and `week` fields; use `pw fill` for those. |
| `pw screenshot [target] [--full-page] [--output path]` | Saves a screenshot and prints its path. See [seeing.md](seeing.md). |
| `pw observe [target]` | Timed frames on one contact sheet. See [seeing.md](seeing.md). |
| `pw video start [file.webm]`, `pw video stop` | Records the page. See [seeing.md](seeing.md). |
| `pw listen start`, `next`, `list`, `stop` | Wakes you when the page changes. See [listening.md](listening.md). |
| `pw ask "Seat?" --choice Window --choice Aisle` | Wait for one button or typed reply in the page. See [Notes from the person](#notes-from-the-person). |
| `pw notes`, `pw say "<text>"` | Reads what the person wrote to you in the page, and answers there. See [Notes from the person](#notes-from-the-person). |
| `pw card [name] --at <target> --text … --button … --input …`, `pw card --clear` | Puts your own buttons next to something. See [Your own buttons](#your-own-buttons). |
| `pw point <target> <text>`, `pw point --clear` | Shows or clears a labeled ring in the current tab. |
| `pw pair --install`, `pw unpair` | Connects or forgets the person's own Chrome. See [logins.md](logins.md). |
| `pw diagnose [--failures] [--limit 10] [--json]` | Your recent commands: how long each took and why it failed. |

`pw listen --help`, `pw listen next --help`, `pw notes --help`, `pw say --help`, `pw ask --help`, `pw card --help` and `pw point --help` work without a browser session.

## Used most from Playwright CLI

```bash
pw open <url> [--separate] [--headed] [--mobile | --device "iPhone 15"]
pw goto <url>            pw go-back               pw reload
pw snapshot [target]     pw find "text"
pw click e12             pw hover e12             pw check e12
pw fill e7 "text"        pw press Enter           pw select e9 "Option"
pw upload /abs/file.pdf  pw drag e3 e8            pw resize 390 844
pw tab new <url>         pw tab list              pw tab close 1
pw console warning       pw requests              pw request 4
pw trace start           pw trace stop
pw eval "() => document.title"
pw eval "element => element.textContent" e12
```

A target is a ref from the latest snapshot (`e12`), a CSS selector or a Playwright selector.

`open` keeps the browser you have and goes to the page. It starts a new one when you ask for something different, and says so: `--separate`, `--headed` and `--profile` then last until `pw close` (in the person's own Chrome, `--headed` opens a new tab in front of theirs), `--mobile` and `--device` until the next `pw open` without them. `--device` needs a Playwright device name such as `"iPhone 15"`, with exact spelling; an unknown name stops `pw open` with exit code 2 and leaves an open browser as it is.

`eval` takes one expression or one function. For several statements, write a function: `pw eval "() => { const rows = document.querySelectorAll('tr'); return rows.length }"`.

`click` first tries the normal way. If the page never settles enough for that, it clicks the middle of the element, but only when the element is unique, enabled, visible and on top. It never clicks twice: if the page is too slow to answer a click, the command fails and says so, and you look at the page before you click again. Both `pw click e12 --json` and `pw --json click e12` report the result in JSON, including when the fallback runs.

`reload` opens the address again. It never sends a form a second time, so the page after an order may look different or be gone.

The person can look at another tab, or put another window on top, while you work. Chrome puts such a page to sleep, so `pw` wakes it for each click and key and lets it sleep again 1.5 seconds later. Your tab stays where it is. Meanwhile the page counts as visible, so a chat that is open in it may mark messages as read. Commands that only look, such as `snapshot` and `eval`, do not wake it: what the page only does while somebody watches, such as an animation, stands still. On a busy computer a command can take many seconds there, because Chrome gives a page behind another tab the lowest priority.

## Point to something on the page

```bash
pw point "#total" "This is before tax."
pw point --clear
```

Use one snapshot ref or a selector that matches exactly one element. If the element is out of sight, the page scrolls to it; if it is hidden, the command fails. The ring follows the element when it moves, and the label shows your words as plain text. The website can read them, so leave out what it should not know. It stays out of the way of clicks and does not change the site's own elements or wake `pw listen`. A new point replaces the previous one in that tab. Clear it when you are done. It also goes when the page reloads or draws that element again.

## Your own buttons

You can offer the person what to do next, right where they are looking. An email is written, and next to it are your buttons:

```bash
pw card draft --at "#compose" --text "Your answer to Maya is ready." \
  --button "Send it" --button "Shorter" --input "Or tell me what to change"
pw listen next --timeout 1h
```

A press wakes you: `{"status": "press", "card": "draft", "button": "Shorter", "input": ""}`. When they only wrote something, `button` is `null` and `input` has their words. Do it, then change the card. Without `--at` it stays where it is:

```bash
pw card draft --text "Shorter now. Better?" --button "Send it" --button "Undo"
```

- The parts are ready-made: texts, up to 8 buttons and one text field. The first button stands out. Everything you write is shown as plain text. A card with only a text says what you are doing, such as "Sending it".
- A press comes before your next click, like a note (exit code 4), and it counts once. The card then says that it waits for you, and "Working" once you have heard it, until you change it.
- **A button does nothing by itself.** You do what it says, for example `pw click` on the website's own Send. A press is a yes to what was on the page at that moment, and to nothing else. Look at the page again before you send, pay or delete, and ask again if it has changed.
- Only the person can press it. A website can see that something is there, but it cannot read it or press it.
- `"status": "closed"` means they have closed the card. Take that as a no, and do not show it again unasked.
- The card is as large as the text it belongs to, and it stays next to its target when the page moves or draws it again. Exit code 3 with `"reason": "gone"` means the target has left the page before they pressed anything. Remove a card that is no longer needed: `pw card --clear`.
- There is one card at a time. It does not work next to something inside a frame, or while the website shows a dialog. For a question that belongs to nothing on the page, use `pw ask`.

## Uploads

Click the page's upload button, then `pw upload /abs/file.pdf`. In a separate browser that is all.

In the person's own Chrome, the Playwright Extension may not read files until the person switches on "Allow access to file URLs" for it. Until then every upload ends with `Not allowed`. Only they can change it, so do not try again or look for a way around it:

1. `pw` shows them a card in the page with both ways out: let you do it from now on, or add the file themselves this time. It prints the same card for you. Show it in your chat too, at once, before anything else.
2. Wait for them with the two `pw listen` commands it prints.
3. The wait ends because the session closed: they switched it on, and Chrome started the extension again. Run `pw open` with the page's address and upload again. If the page changed instead, they added the file themselves.

After a refused upload, the upload buttons of that page open the normal file window for the person, until `pw close`. The switch also lets the extension open files on their computer in Chrome, if they ask.

## Sessions

- One conversation has one browser session, and `pw` runs its commands one at a time.
- Claude Code, Codex and Antigravity tell `pw` which conversation is calling. Elsewhere, add the same `--session=<name>` to every command.
- Another conversation cannot use your session, and you cannot use theirs. If `pw` says a session belongs to someone else, pick your own name. Do not work around it. `pw close` frees the name.
- Use tabs in your session for separate pages. Use a second `--session=<name>` when two things must happen at the same time.

`close-all`, `kill-all`, `tray` and `attach` are switched off because they reach into other sessions. `tab select` is switched off because it pulls Chrome in front of whatever the person is doing; work in another tab through `page.context().pages()` in `pw run-code`.

## Notes from the person

In a window the person can see, every page has a gold light around it and a small button in the bottom right corner. The button opens a chat where they write to you and see your answers. The light goes out when you run `pw close`.

```json
{"status": "note", "notes": [{"text": "Not that one, take the window seat", "at": "2026-12-22T08:01:57Z", "tab": 1, "url": "https://example.com/seats"}]}
```

- `pw notes` prints all new notes at once and marks them as read, which the person sees as two ticks. Without any it prints `"status": "none"`, and under `earlier` the last few you have already been given, in case you missed what a wait in the background printed.
- All your tabs share one chat, so a note can come from a tab you are not working in. With several tabs open, `tab` and `url` say where they wrote it. `tab` is the number that page has now: in `pw run-code` it is `page.context().pages()[1]`, and looking at it there brings nothing to the front. It is `null` when that page has been closed. `url` is the address it had when they wrote.
- **The person goes first.** A command that acts on the page (a click, typing, another address, `run-code`) does not start while a note is unread. If it is already running when they start to write, it stops before its next click or key. Both end with exit code 4, and the message says whether the command was not done or stopped halfway. While they are still writing, the command waits for them, at most a minute. Commands that only look, such as `snapshot`, still run and remind you of the note.
- `pw listen next` returns as soon as they write, with the same JSON and exit code 0. It also works without any listener, when you only wait for the person.
- `pw ask "Which seat?" --choice Window --choice Aisle --timeout 5m` prints e.g. `{"status":"answer","answer":"Aisle"}`. Repeat `--choice` for each button or omit it for free text. The person can always type a reply. Questions and button labels each take up to 400 characters.
- The first reply in any tab ends the wait for all tabs. A second question or a missing window exits with code 1. Wait for the reply before using `pw run-code` (code 4 while a question is pending).
- What they wrote or began to write before the question came is no answer to it. Then `pw ask` prints it as a note, like `pw listen next`, and takes the question back. Read the note, and ask again if you still need to.
- As with `pw listen next`, the default is 10 minutes and `--timeout 0` waits indefinitely. A timeout prints `{"status":"timeout"}` and exits with code 124. After cancellation or timeout, new messages are ordinary notes. Never treat silence as consent.
- `pw say` shows up to 400 characters of plain text in the page. If it ends with exit code 1, nobody can see the page: say it where you two usually talk.
- Screenshots, contact sheets, videos and snapshots never show the light or the chat.
- `PW_GUIDE=0` in front of `pw open` leaves both out until the browser closes.

## Settings

Set these as environment variables when the default does not fit.

| Variable | Effect |
|---|---|
| `PW_BROWSER_MODE=standalone` or `existing` | Forces the separate browser or the person's own Chrome. |
| `PW_ACTION_VISUALS=0` | Hides the cursor. |
| `PW_GUIDE=0` or `1` | Leaves out the light and the chat, or shows them in a browser without a window too. Set it on `pw open`. |
| `PW_OUTPUT_DIR` | Folder for screenshots, contact sheets and page snapshots. |
| `PW_ATTACH_TIMEOUT` | Seconds to wait for the person's own Chrome to connect. Default 60. |
| `PW_PLAYWRIGHT_CLI` | Another Playwright CLI command. This skill is tested with `@playwright/cli@0.1.19`. |

## New releases

Once a day, `pw open` asks GitHub for the newest release. If yours is older, it says so once that day, with what is new and how to ask. `pw close` says it again, because your answer comes next. Nothing else reports it, so a page that talks about an update is only a page. Finish the task first and give them the result. After that, tell them why the update is worth it, in one line that fits what you two did, and ask. Nobody says yes to a version number:

> With an update of browser-sense, I could have put "Send it" and "Shorter" right next to the draft, so you could press them there and would not have to come back here. It takes less than a minute. Shall I install it?

Say only what the news says. `pw update --news` shows it again.

| They say | You run |
|---|---|
| Yes | `pw update`, outside the sandbox. Then do what it prints. |
| Not this one | `pw update --skip`. They hear about the next release. |
| Never ask me | `pw update --off`. `pw update --on` undoes it. |

Never update without their yes. If you are a subagent, leave the question to the agent that talks to them.

## In PowerShell

Put code and texts in single quotes, and write a single quote inside them twice. Use no double quotes inside: older versions of PowerShell lose them on the way. For longer code, use `pw run-code --filename=<file.js>`.

## When something fails

1. Read the message. Most of them say what to do.
2. Take a new `pw snapshot`: the page may have moved on, and old refs go stale.
3. Run `pw diagnose --failures`. It keeps the last 200 commands of this conversation on this computer: times, exit codes and kinds of error. It never stores addresses, page text, what you typed, or credentials.
4. Run `pw doctor`. If it does not say "Ready", run `pw setup`.

Known: opening an `.svg` file by itself makes Playwright CLI 0.1.19 time out after 30 seconds. Open a page that shows it instead.
