# Twiggy + Genie

Food ordering that an AI assistant can do safely. Twiggy is a small commerce backend with an MCP
server and a website. Genie, its chat agent, uses the same MCP tools as any other assistant.

Every safety rule (allergens, diet, spending limits, confirmation) lives in the backend. The model
can be wrong; the backend refuses.

**Live:** https://twiggy-genie-gq13.onrender.com (MCP endpoint: `/mcp`)

## Run it locally

You need [uv](https://docs.astral.sh/uv/), Node 22 or newer, and Docker, which is used only for the
local database.

```
uv run python -m scripts.dev
```

This starts Postgres, creates the tables, loads the dataset and serves http://localhost:8000.
Settings have working defaults; `.env.example` lists them. Only Genie needs one more: copy
`.env.example` to `.env` and add a free Gemini key. Everything else works without it.

## Get a test token

```
curl -X POST https://twiggy-genie-gq13.onrender.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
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
| `view_cart` | Items, delivery fee, total, delivery time, limits |
| `preview_order` | Checks the cart and issues a confirmation id, valid for 10 minutes |
| `place_order` | Orders, given a valid confirmation id |
| `track_order` | Status and minutes left |
| `cancel_order` | Possible until the kitchen starts |

A refusal comes back as an MCP error with `{"ok": false, "code", "message", "alternatives"}`.

Some orders need a second yes: above ₹2,000, above the profile budget, or when the user has an
allergen the restaurants do not record. The first `place_order` then answers
`needs_second_confirmation` and orders nothing. Call `preview_order` again and confirm once more.

## Genie

`app/genie/` is a hand-written loop: the model picks tools, we run them through our own `/mcp`, and
stop after eight calls. What the model cannot do is decided by code, not by the prompt:

- It is never offered `place_order`. When the user's whole message is a clear yes, and Genie's last
  message was an order preview, code places that order.
- `cancel_order` is offered only when the user's message asks to cancel.
- Allergies and spending caps in a message are saved before the model sees it.
- A rupee amount that no tool returned is removed from the reply.

The model is a setting (`GEMINI_MODEL`), with a second one used when the first is out of quota.

## Evals

```
uv run python -m evals.run http://127.0.0.1:8000 first-run --limit 25
```

This sends the sample intents to Genie as new users and scores the orders, carts and tool log, not
Genie's own words. Each finished intent is saved at once to `eval_results/`, so if the model's
daily quota runs out, the same command carries on later. Results: [eval_results](eval_results/README.md).

## Deploy

`render.yaml` describes the service for Render; the database is on Neon. Render asks for
`DATABASE_URL` and `GEMINI_API_KEY` once. After that, every push to `main` whose tests pass is deployed. To undo a bad
deploy, open the service's deploys in Render and roll back to the last good one.

After each deploy, check the live site in under a minute:

```
uv run python -m scripts.smoke https://twiggy-genie-gq13.onrender.com
```

## Tests

```
uv run pytest
```

The tests start the real server on a separate Postgres database and call it with an MCP client.
To run them against a deployed site, set `TWIGGY_URL`. Tests that need the database are skipped.
