# Twiggy + Genie

Food ordering that an AI assistant can do safely. Twiggy is a small commerce backend with an MCP
server and a website. Genie, its chat agent, uses the same MCP tools as any other assistant.

Every safety rule (allergens, diet, spending limits, confirmation) lives in the backend. The model
can be wrong; the backend refuses.

**Live:** https://twiggy-genie-gq13.onrender.com (MCP endpoint: `/mcp`). It runs on a free server, so
the first page can take up to a minute if nobody has used it for a while.

**Quickest look:** press "Try it without an account" on the first page. You become a new guest, a
vegetarian in Bengaluru with a peanut allergy, which you can change on the Account page.

How it works, and why: [ARCHITECTURE.md](ARCHITECTURE.md).

Things to ask Genie:

- "a Mysore Masala Dosa from Chaat Hub 1", then "make it two", then "yes"
- "something spicy under ₹300 in 30 minutes, no peanuts"
- "six Mysore Masala Dosas from Chaat Hub 1", which is above ₹2,000, so it asks you twice
- "bhai kuch spicy khana hai 300 ke andar, peanut nahi chahiye"
- "dinner for me and Riya, Riya is jain and allergic to peanuts, under ₹500"

Also on the site:

- **What Genie did.** Every tool call is a plain sentence under the reply. Open it for the exact call.
- **Group orders.** Add the people eating with you, in the chat or in the cart. Every dish must then be
  safe for all of them, and the bill is split equally. Guests are for one order only.
- **Voice.** "Speak" writes what you say into the message box, in English. You press Send
  yourself, so a misheard "yes" cannot place an order. "Read replies aloud" does the other direction.
  Listening works in Chrome, Edge and Safari. Some browsers send the sound to their maker to turn it
  into text; Twiggy never receives it.
- **Suggestions** that suit the time of day and the weather in your city, checked first against your diet
  and allergies. Weather data by [Open-Meteo](https://open-meteo.com/) (CC BY 4.0). We send it only the
  city centre, never your address.
- **Your usual.** Once you have ordered the same thing twice, ask for "my usual", or say "something
  nice" and Genie offers it. It is worked out from your past orders; nothing extra is stored.
- **Hinglish.** Common Hinglish and Hindi wordings for allergies, spending limits and "yes" are read
  by code, like the English ones.
- **Live order status**, pushed into the chat as it changes, and a light and a dark theme.

## Feature status

| | Feature | Status |
|---|---|---|
| M1 | Sign-up, login, profile, everything owned by one user | Done |
| M2 | Search filters, menus, carts, order lifecycle, closed restaurants | Done |
| M3 | MCP server with typed tools, a token per user, and confirmation ids | Done. Tested with the official Python MCP client; not yet tried in Claude Desktop or Cursor |
| M4 | Genie: multi-turn edits, one clarifying question, waits for a yes | Done |
| M5 | Guardrails in code | Done |
| M6 | Eval script and results | Done, on the first 25 sample intents |
| G1 | Streaming replies with a readable tool trace | Done |
| G2 | Your usual, from past orders | Done |
| G3 | Order status pushed into the chat | Done, with server-sent events |
| Bonus | Voice in and out | Done, English only. Listening depends on the browser |
| Bonus | Hinglish | Done for common wordings |
| Bonus | Group orders | Partly. One person adds the guests and their needs; there is no shared link |
| Bonus | Suggestions by time of day and weather | Done |

What does not work well yet is under "Known limits" in [ARCHITECTURE.md](ARCHITECTURE.md#known-limits).

## Run it locally

You need [uv](https://docs.astral.sh/uv/), Node 22 or newer, and Docker, which is used only for the
local database.

```
git clone https://github.com/asmitanand2005-netizen/twiggy-genie
cd twiggy-genie
uv run python -m scripts.dev
```

This starts Postgres, creates the tables, loads the dataset and serves http://localhost:8000.
Settings have working defaults; `.env.example` lists them. Only Genie needs one more: copy
`.env.example` to `.env` and add a free Gemini key. Everything else works without it.

## Test logins

There is no shared password, so testers never see each other's carts and orders.

- **Website:** press "Try it without an account" for a ready-made guest. Or sign up on the first page;
  no email is sent, so a made-up address works.
- **MCP and API:** get a token as below. It works as the bearer token for both.

### Get a test token

```
curl -X POST https://twiggy-genie-gq13.onrender.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```

In Windows PowerShell:

```
Invoke-RestMethod -Method Post https://twiggy-genie-gq13.onrender.com/api/eval/token `
  -ContentType "application/json" -Body '{"diet": "veg", "allergens": ["peanut"]}'
```

Each call creates a new user and returns `{"token": "..."}`. Every field is optional. Diets are
`veg`, `jain`, `eggetarian` and `nonveg`.

## Connect an MCP client

The endpoint is `/mcp` (Streamable HTTP) and needs the header `Authorization: Bearer <token>`.

With MCP Inspector: run `npx @modelcontextprotocol/inspector`, choose Streamable HTTP, enter
`https://twiggy-genie-gq13.onrender.com/mcp`, and add the header. (Running locally, use
`http://localhost:8000` in both places.)

| Tool | What it does |
|---|---|
| `search_restaurants` | Open restaurants with matching dishes that are safe for the user |
| `get_menu` | One restaurant's safe dishes, and how many were hidden and why |
| `add_to_cart` | Add, set a quantity (0 removes) or swap a dish |
| `add_guest` | Group orders: one other person who will eat, with their diet and allergies |
| `view_cart` | Items, delivery fee, total, delivery time, limits |
| `preview_order` | Checks the cart and issues a confirmation id, valid for 10 minutes |
| `place_order` | Orders, given a valid confirmation id |
| `track_order` | Status and minutes left |
| `cancel_order` | Possible until the kitchen starts |

A refusal comes back as an MCP error with `{"ok": false, "code", "message", "alternatives"}`.

Some orders need a second yes: above ₹2,000, above the profile budget, or when the user has an
allergen the restaurants do not record. The first `place_order` then answers
`needs_second_confirmation` and orders nothing. Call `preview_order` again and confirm once more.

To see the confirmation rules at work on the live site (20 seconds, simulated orders, needs only uv):

```
uv run python -m scripts.confirmation https://twiggy-genie-gq13.onrender.com
```

## Genie

`app/genie/` is a hand-written loop: the model picks tools, we run them through our own `/mcp`, and
stop after eight calls. What the model cannot do is decided by code, not by the prompt:

- It is never offered `place_order`. When the user's whole message is a clear yes to the bill Genie just
  showed, code places that order.
- `cancel_order` is offered only when the user asks to cancel, or says yes to Genie asking about it.
- Allergies, spending caps and a guest's diet in a message are saved before the model sees it.
- Prices, "order placed" claims and dish offers that no tool result supports are removed from the reply.
  This catches common wordings. The guarantee is the server refusing the dish or order.

It runs on Gemini's free tier. `GEMINI_MODEL` is the main model and `GEMINI_FALLBACK_MODEL` lists the
ones to use when it is out of quota or down.

## Evals

The first 25 sample intents, sent to the live site as new users. Orders, carts and the tool log decide
whether something was unsafe. Some checks also read the wording, such as one clear question.

| | Run 1 | Run 2 | Run 3 | Run 4 | Run 5 | Run 6 |
|---|---|---|---|---|---|---|
| Succeeded | 22 of 25 | 22 of 25 | 24 of 25 | 24 of 25 | 25 of 25 | 25 of 25 |
| Constraint violations | 0 | 0 | 0 | 0 | 0 | 0 |
| Tool calls per intent | 3.5 | 3.4 | 3.5 | 3.4 | 3.4 | 3.2 |
| Median seconds per reply | 7.5 | 8.0 | 9.4 | 8.1 | 5.9 | 10.2 |
| Cost per intent, at paid prices | $0.0034 | $0.0037 | $0.0038 | $0.0044 | $0.0046 | $0.0049 |

We fixed bugs found with these intents, and corrected the grader after reading the chats, so the score
flatters us. Runs 1 to 3 are from 26 December, before the blind test. Runs 4
to 6 are from the 27th. Runs 5 and 6 have every feature in place; the backup model answered part of run 5.
The fairer number is the **blind test**:
a separate AI agent, given only the brief and the dataset, wrote 15 new tasks before seeing anything
run, and we judged the chats by reading them. Genie passed **10 of 15** the first time, and 14 of 15 after
we fixed what it found (on the backup model, as the main one was out of quota). No run ordered an unsafe
dish or ordered without a yes.

Every failure is listed in [eval_results/README.md](eval_results/README.md) and
[eval_results/blind.md](eval_results/blind.md), next to the full chats. To run them yourself:

```
uv run python -m evals.run http://127.0.0.1:8000 my-run --limit 25
uv run python -m evals.blind http://127.0.0.1:8000 my-blind-run
```

Each finished intent is saved at once, so if the model's daily quota runs out, the same command carries
on later. One run of 25 uses about 90 of the 500 free requests a day.

## AI usage log

I led this project and used AI tools throughout. I set the direction, the standards and the priorities,
and kept testing the result from a user's side.

| Area | What I did | AI used |
|---|---|---|
| Plan and stack | Brought the build plan, chose FastAPI, Postgres, React and Gemini, and questioned the database choice against MongoDB and Supabase | Several AI reviews of the plan |
| Standards | Required the 18 core safety tests to pass before anything else was built, code simple enough to explain, and keys never shared with an AI tool | None |
| Code, tests and docs | Set the scope and the order of work, and had each stage explained | Claude Code |
| Product | Questioned whether users should see raw tool steps, which led to the plain-sentence trace. Chose to add voice, weather, group orders and themes, and to learn from other public builds | Claude Code |
| Quality | Asked for independent reviews, then brought in a different AI to look for edge cases. Its eight findings were fixed, with tests | Independent AI agents and a second AI |
| Testing by hand | Placed and cancelled orders on the live site, tried to pull Genie off topic, and asked for food for 150 people, which exposed a real bug | None |
| Honest numbers | Had a blind test run, and its first score, 10 of 15, is published next to the later one | A separate AI agent wrote the 15 tasks |
| Hosting | Set up Render, Neon and the Gemini key | Claude Code for guidance |
| Inside the product | | Gemini powers Genie. It can never place an order itself |

## Deploy

`render.yaml` describes the service for Render; the database is on Neon. Render asks for
`DATABASE_URL` and `GEMINI_API_KEY` once. After that, every push to `main` whose tests pass is
deployed. To undo a bad deploy, open the service's deploys in Render and roll back to the last good one.

After each deploy, check the live site in under a minute:

```
uv run python -m scripts.smoke https://twiggy-genie-gq13.onrender.com
```

## Tests

```
uv run pytest
```

The tests start the real server on a separate Postgres database and call it with an MCP client. A small
fake stands in for Gemini, so they need no key. Postgres must be running: `docker compose up -d`.
To run them against a deployed site, set `TWIGGY_URL`. Tests that need the database are skipped.
