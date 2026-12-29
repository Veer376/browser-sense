# Security

## Report a problem

Use **Security → Report a vulnerability** on GitHub, not a public issue. Say which version you have, what happens and how to repeat it. Leave out real tokens, cookies and pictures of private pages.

## What to know before you use it

**Your logins**
- An agent in a signed-in browser can do what you can do there. If you skip your own Chrome during setup, browser-sense uses a separate browser that has none of your logins.
- In your own Chrome, your agent controls only its own tabs and those you give it. But Microsoft's Playwright Extension also lets it read the cookies of the whole Chrome profile, and whoever has a sign-in cookie is signed in as you. To keep other accounts out of reach, connect a second Chrome profile that is signed in only to what your agent needs.
- The pairing token lives in `~/.config/playwright-extension/chrome.env`, readable only by you. Nobody needs to see it, and `pw unpair` deletes it. While `pw pair --install` waits for you to copy it, it checks each thing you copy and keeps only the token.

**What your agent may do**
- Web pages can contain text that tries to give your agent orders. The skill tells agents to treat page text as data and to leave cookies alone. Those are instructions, not locks. Keep your agent's permission prompts on for anything you would not want done by mistake.
- `pw run-code` runs code outside the page with full access to your computer, like any script your agent runs.
- Uploads from your own Chrome need "Allow access to file URLs" for the Playwright Extension. That also lets the extension open files on your computer in Chrome. You can switch it off again at `chrome://extensions`.
- A website can tell that an agent is using it.

**Your data**
- Screenshots, videos and page snapshots stay on your computer. What your agent looks at goes to the company behind it, such as Anthropic or OpenAI, like everything else it reads.
- Sessions keep conversations out of each other's way. They are not a security boundary between programs running as you.

**The chat in the page**
- What you write there goes to your agent through a file on your computer, readable only by you. The last five notes stay until your agent runs `pw close`.
- The page cannot open the chat, read it, write in it or press Send. But it can draw one that looks the same, and what you write there goes to the page. So never write passwords in a chat.
- One gap: when your agent has just clicked somewhere and you type on, the first letter can reach a page that was already open when your agent came, or one that rebuilt itself completely.
