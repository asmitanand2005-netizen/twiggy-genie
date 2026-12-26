# Twiggy + Genie

Food ordering that an AI assistant can do safely. Twiggy is a small commerce backend with an MCP
server. Genie, its own chat agent, will use the same MCP tools.

Every safety rule (allergens, diet, spending limits, confirmation) lives in the backend. The model
can be wrong; the backend refuses.

**Live:** https://twiggy-genie-gq13.onrender.com (MCP endpoint: `/mcp`)

## Run it locally

You need [uv](https://docs.astral.sh/uv/) and Docker, which is used only for the local database.

```
uv run python -m scripts.dev
```

This starts Postgres, creates the tables, loads the dataset and serves http://localhost:8000.
Settings have working defaults; `.env.example` lists them.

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

## Deploy

`render.yaml` describes the service for Render; the database is on Neon. Render asks for
`DATABASE_URL` once. After that, every push to `main` whose tests pass is deployed. To undo a bad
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
