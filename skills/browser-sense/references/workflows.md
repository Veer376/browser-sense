# Patterns that work

## Fill in a form

```bash
pw open https://example.com/form
pw snapshot
pw fill e4 "Asha Rao"
pw replace e6 "0412 555 019"      # a field that reformats what you type
pw select e8 "Morning"
pw click e10
pw snapshot                       # read the result before you report it
```

## Check a site you are building

```bash
pw open http://localhost:3000 --mobile
pw screenshot
pw console warning
pw requests
```

Look at the screenshot, not only the snapshot: overlap, cut-off text and wrong colours show only there. For an animation or a loading state, use `pw observe`.

A page that is too wide for the phone appears zoomed out, as it does on a real one. This lists what sticks out:

```bash
pw eval "() => [...document.querySelectorAll('body *')].filter(e => e.getBoundingClientRect().right > screen.width + 1).map(e => e.outerHTML.slice(0, 80))"
```

## Show the person what you did

Practise the steps, then record them in one command, so that the video has no waiting in it:

```bash
pw video start /abs/path/checkout.webm --size 1280x720 && pw click e4 && pw click e9; pw video stop
```

## Do something else until the page changes

```bash
pw listen start '#build-status' --name build --on text --match '/passed|failed/i'
pw listen next build --timeout 1h     # in the background, if your harness wakes you
```

If the change is only in an attribute (the text stays the same), watch the attribute:

```bash
pw listen start '#status' --name state --on attr --attributes data-state
pw listen next state --timeout 1h
```

`pw listen next` returns when the attribute changes. Shortened, it prints:

```json
{"status": "event", "listener": "state", "kind": "attr", "attr": "data-state", "before": "online", "after": "away", "count": 1}
```

Two waits at once need two listeners with different `--name`s. `pw listen next` without a name returns for whichever changes first.

## Take orders from a chat

For "listen to this chat, and do what I write there". Open it in a browser that remembers the login ([logins.md](logins.md)), go to the conversation, and find the message list and the attribute that identifies a message ([listening.md](listening.md#chats-and-feeds)). Then:

```bash
pw listen start '<message list>' --name chat --on added --key data-id --new-at end --debounce 2s
pw listen next chat --timeout 1h
```

Do the work in a second browser. The chat stays open, and you miss nothing they write meanwhile:

```bash
pw --session=<new-name> open http://localhost:3000 --mobile
pw --session=<new-name> screenshot
pw --session=<new-name> close
```

Answer in the chat in a sentence or two, the way people write there. Use a selector for the message box instead of a ref, so that you need no new snapshot for each answer:

```bash
pw replace '[role=textbox]' "Fixed. The button is back on the screen." --submit
```

Then run `listen next` again, and keep going until they tell you to stop.

## Work on several pages

One after the other, in the same tab: `pw goto https://example.com/b`. Only when you need two at once:

```bash
pw tab new https://example.com/b
pw tab list
pw tab close 1                    # as soon as you have what you need from it
```

Commands act on the current tab. To read or use another one without switching to it:

```bash
pw run-code "async page => { const other = page.context().pages()[1]; return await other.title(); }"
```

`pw run-code --filename=/abs/path/steps.js` runs a longer script in one go. It runs outside the page with full access to the computer, so use it only with code you wrote.
