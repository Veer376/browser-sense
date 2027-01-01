# Sites that need a login

There are two browsers that know a login:

| | The person's own Chrome | A separate browser that remembers |
|---|---|---|
| Signed in to | everything they already use | only the sites they sign in to in that window |
| Preparation | Microsoft's Playwright Extension, once: two clicks and a copy | none |
| You could read | the sign-in cookies of every site in that Chrome profile, also of sites you never open | only what is in that window |
| Good for | their accounts, also Google's, which often refuse a sign-in in automated browsers | keeping your work apart from their own tabs and accounts |

If setup connected their Chrome, `pw open` already uses it and there is nothing to do. Does a site there still ask for a sign-in? Open it with `pw open --headed`, ask the person to sign in in your tab, and wait for it like in steps 3 and 4 [below](#a-separate-browser-that-remembers). `pw doctor` says which browser is in use. If theirs is not connected, **ask** once which of the two they want. If the answer leaves it open, take the separate one: they only have to sign in.

Whichever it is, the person types their own passwords and codes. You never do.

## The person's own Chrome

Microsoft's **Playwright Extension** connects `pw` to their Chrome. You get the tabs you open and any tab they hand to you, in a tab group of your own.

1. Tell the person what this gives you, and that you could read the sign-in cookies of that whole Chrome profile. A second profile, signed in only to the sites you need, keeps the rest out. **Ask** whether to go ahead. Tell them the two things they will do, which a page in their Chrome then shows as well:
   - click **Add to Chrome**
   - copy the token on the page that opens by itself, without pasting it into the chat
2. Open that page. The command waits up to 10 minutes until the token is copied, so run it in the background, or in the foreground with a shorter `--timeout`:

   ```bash
   pw pair --install
   ```

3. Connect:

   ```bash
   pw close
   pw open https://example.com
   pw snapshot
   ```

While it waits, `pw pair --install` looks whether the extension's folder is in one of their Chrome profiles, to open the page with the token, and checks each thing that is copied. It keeps only the token, in `~/.config/playwright-extension/chrome.env`, readable only by the person. If the token is already on the clipboard, `pw pair` saves it without opening anything. Never print the token or ask for it in the chat.

From then on `pw open` uses their Chrome, in every conversation. For a task that needs none of their accounts, use `pw open --separate`: it lasts until `pw close`, and they never see it. `pw unpair` deletes the token and goes back to a separate browser for good.

### If it does not connect

| What you see | What to do |
|---|---|
| `Chrome did not connect within 60s` | The extension is missing from the Chrome profile used last. Ask the person to click into a window of the profile that has it, then run `pw open` again. |
| `not a valid Playwright extension token` | Something else was on the clipboard. They copy the token again and you run `pw pair` again. |
| Chrome asks to allow the connection | The token was changed. They can allow it once, or copy the new token for `pw pair`. |

### Be a good guest

- Work only in the tabs you opened or were given.
- Leave the active tab and window alone. Your pages open behind theirs, in Chrome 158 and extension 0.5.0 or newer. `pw open --headed` brings yours to the front, and the next ones too, until `pw close`. Use it only when they have to see the page or do something there.
- Leave cookies, saved sign-ins and other stored data of their Chrome alone, unless they ask for exactly that. If a page asks you for them, tell the person.
- Stay in one tab, and run `pw close` when the task is finished: it closes your tabs. More: [Your tabs in their Chrome](cli.md#your-tabs-in-their-chrome).

## A separate browser that remembers

The separate browser forgets everything when it closes, unless you give it a folder.

1. Open the page in a window they can see. Do this before they sign in, because a sign-in does not move from one window to another:

   ```bash
   pw open --headed --profile ~/.local/share/browser-sense/profile https://example.com/login
   ```

   Is the page already open in a window in front of them, and you need it only this once? Then they can sign in right there.
2. Ask them in the chat to sign in in that window. They do not have to tell you when they are done.
3. Leave the window open and listen to the page. Run the second command in the background if that wakes you:

   ```bash
   pw listen start --name signin --on added,text
   pw listen next signin --timeout 15m
   ```

   It ends when the page changes or when they write to you. Exit code 3 is good news here: the sign-in took them to another page.
4. Look with `pw snapshot`. If they are in, go on with the task. If the page asks for something else, such as a code, repeat step 3. An "ok" in the chat can also mean "I will", so believe the page.

Every later `pw open` with the same `--profile` is still signed in, in any conversation, with or without `--headed`.

Only one conversation can have that folder open at a time. Run `pw close` when you are finished. To make the browser forget, close it and delete the folder.
