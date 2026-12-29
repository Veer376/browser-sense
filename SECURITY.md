# Security

## Report a problem

Please use **Security → Report a vulnerability** on GitHub, not a public issue. Leave out real tokens, cookies and screenshots of private pages. Say which version you have (`git log -1` or the date you installed it), what happens and how to repeat it.

## What to know before you use it

- An agent in a signed-in browser can do what you can do there. Setup asks you to connect your own Chrome. If you skip that, browser-sense uses a separate browser that has none of your logins.
- In your own Chrome, your agent controls only its own tabs and those you give it. But Microsoft's Playwright Extension also lets it read the cookies of the whole Chrome profile, and whoever has a sign-in cookie is signed in as you. The skill tells agents to leave them alone, but that is an instruction, not a lock. To keep other accounts out of reach, connect a second Chrome profile that is signed in only to what your agent needs.
- Web pages can contain text that tries to give your agent orders. The skill tells agents to treat page text as data, but that is an instruction to the agent, not a guarantee. Keep your agent's permission prompts on for anything you would not want done by mistake.
- `pw run-code` runs code outside the page with full access to your computer, like any script your agent runs.
- The pairing token lives in `~/.config/playwright-extension/chrome.env`, readable only by you. Nobody needs to see it. `pw unpair` deletes it. While `pw pair --install` waits for you to copy it, it checks each thing you copy and keeps only the token.
- Your agent can upload files from your own Chrome only after you switch on "Allow access to file URLs" for the Playwright Extension. That switch also lets the extension open files on your computer in Chrome. You can switch it off again at `chrome://extensions`.
- browser-sense saves screenshots, contact sheets, videos and page snapshots on your computer and sends them nowhere. The ones your agent looks at go to the company behind it, such as Anthropic or OpenAI, like everything else it reads.
- A website can tell that an agent is using it.
- What you write in the chat inside a page goes to your agent through a file on your computer, readable only by you. The last five notes stay there until your agent runs `pw close`. The page cannot open the chat, read it, write in it or press Send. There is one gap: when your agent has just clicked somewhere and you type on, the first letter can reach a page that was already open when your agent came, or one that rebuilt itself completely. A page can also draw a chat that looks the same; what you write in that one goes to the page. So don't write passwords there.
- Sessions keep conversations out of each other's way. They are not a security boundary between programs running as you.
