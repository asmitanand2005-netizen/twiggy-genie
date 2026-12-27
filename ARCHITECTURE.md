# Architecture

The idea in one sentence: **the model may suggest anything, but only the backend decides what is
allowed.** Allergens, diet, spending limits and confirmation are checked in one place, whichever
assistant is asking.

## The parts

```mermaid
flowchart LR
    Other["Claude, Cursor,<br/>MCP Inspector"] -->|bearer token| MCP
    Site["Website (React)"] -->|chat| Genie
    Site -->|browse, cart, orders| REST
    Genie["Genie<br/>app/genie"] -->|same tools, user's token| MCP
    Genie <-->|text and tool calls| Gemini
    MCP["MCP server<br/>app/mcp_server.py"] --> Services
    REST["REST API<br/>app/api"] --> Services
    Services["Services<br/>app/services + app/rules.py"] --> DB[(Postgres)]
```

Everything except Postgres and Gemini is one FastAPI process, which is simple to deploy and explain.

| Folder | Job |
|---|---|
| `app/rules.py` | The safety rules, as plain functions with no database |
| `app/services/` | What Twiggy does: search, cart, checkout, orders, users. Calls the rules |
| `app/mcp_server.py` | Describes the tools (the eight in the brief, plus `add_guest`) and turns refusals into MCP errors. No rules here |
| `app/api/` | The same services for the website, plus the chat stream and test tokens |
| `app/genie/` | The agent |
| `web/` | The website |
| `evals/`, `tests/` | How we know it works |

## One request: "a dosa under ₹400, no peanuts"

1. The website posts the message to `/api/chat`. `history.start_turn` saves it.
2. Code reads the message first (`gates.py`) and saves "no peanuts" and ₹400 to the cart's limits.
   Now they hold even if the model forgets them.
3. Gemini gets the profile, the cart, the recent messages and the tools it may use this time, never
   `place_order`.
4. It asks for `search_restaurants`, `add_to_cart` and `preview_order`. Genie calls each through our
   own `/mcp` with the user's token, and streams every call to the screen.
5. Code checks the model's words (`replies.py`), then adds the bill, the address and the question.
6. The user says "yes". Code places the order. The model takes no part in this step.

## Confirmation

The rule from the brief: `place_order` must never succeed without a valid, unexpired confirmation id
from `preview_order`, and Genie always waits for a yes. Those are two different questions, answered
in two places.

| Question | Who answers it | Where |
|---|---|---|
| Was exactly this order previewed? | The server, for every client | `app/services/checkout.py` |
| Did the user say yes to it? | Genie's code, for our own chat only | `app/genie/loop.py`, `gates.py`, `history.py` |

### On the server

`preview_order` checks the cart, then saves a row in `confirmations`: whose it is, the cart's version,
the total, every line and its price, the address, why a second yes may be needed, and an expiry 10 minutes away. The id is
random, so it cannot be guessed. Every change to the cart raises its version.

`place_order` takes only that id. In one transaction, with the user's cart row locked, it checks:

| Check | If it fails |
|---|---|
| The id exists and belongs to this user | `confirmation_not_found` |
| It has not already made an order | returns that same order, not a second one |
| It is less than 10 minutes old | `confirmation_expired` |
| The cart is the version that was previewed | `cart_changed` |
| The address is the same | `address_changed` |
| The restaurant is still open, every dish still safe, the total within the cap | `restaurant_closed`, `allergen_conflict`, `diet_conflict`, `over_max_total` |
| The total, each line's price and the reasons for a second yes are the same | `order_changed` |

The lock is why two calls at the same moment make one order. The second row is why a network
retry is harmless.

**Two yeses.** Above ₹2,000, above the user's usual budget, or with an allergen the restaurants do not
record, the first `place_order` answers `needs_second_confirmation` and orders nothing. It stores a
snapshot of what was approved. Only a new preview of exactly the same order gives an id that can
place it. Repeating the first id never counts as the second yes.

### In Genie

- The model is never given `place_order`. If it asks for it anyway, the call is refused.
- When Genie shows a bill, `conversations.pending` stores that preview's id. The next message takes it
  out, in the same transaction, so a yes can only answer the latest bill.
- `gates.is_yes` accepts a message only if the whole of it is a yes. "Yes, but no dairy", "yes?" and
  "yes, 2 please" go to the model as new requests.
- After a side question ("which address?"), code shows the bill again under the answer. So a yes always
  answers the bill on screen.
- The button on the website sends the id itself, and must match the stored one.

### What it cannot prove

**The server cannot know that a person said yes.** It proves that a valid preview of this exact order
existed. Another assistant could call `preview_order` and `place_order` by itself without asking
anyone. We tell clients not to, in the tool descriptions and server instructions, but that is a
request and not a guarantee. A real product would close the gap by sending the confirmation to the
user outside the assistant, such as a push notification or a payment PIN.

In our own chat we go further, because we can see the user's words. Even there, code proves which bill
the yes answered, not that the user read it.

### Try it

This runs the main rules against the live site in about 20 seconds, with simulated orders. You need only
[uv](https://docs.astral.sh/uv/) and a copy of this repository:

```
uv run python -m scripts.confirmation https://twiggy-genie-gq13.onrender.com
```

Each line is an attempt to order and the server's answer. The first three show that an id cannot be
invented, borrowed or used after the cart changed. The next two show that one id makes one order. The
last three show that a big order needs two previews. Expiry and address changes are covered by the tests.

By hand, in MCP Inspector (the README shows how to connect). Make the token with an empty profile, `{}`,
because a budget would ask for a second yes in step 4:

1. `add_to_cart` with `dish_id` D0001, then `preview_order`. Copy the `confirmation_id`.
2. `add_to_cart` with D0001 again. The cart is no longer the one you previewed.
3. `place_order` with the copied id: refused, `cart_changed`. Nothing was ordered.
4. `preview_order` again and `place_order` with the new id: `PLACED`.
5. The same `place_order` once more: the same `order_id`, so no second order.

The matching tests are `test_05_*`, `test_06_*`, `test_07_*` and `test_17_*` in `tests/test_mcp.py`,
and "Ordering needs a yes to the preview" in `tests/test_genie.py`.

## Guardrails

**Allergens and diet.** `rules.why_unsafe` is the only function that decides. Search and menus use it to
hide dishes and say how many were hidden. The cart, the preview and the order use it to refuse. Words
are understood broadly: "groundnut" is peanut, "kaju" is tree nut, "nuts" is both.

**What the data cannot tell us.** Restaurants record seven allergens. For anything else, such as sesame,
we warn that no dish can be proven free of it and ask twice.

**Limits for one order.** "No peanuts today" and "under ₹500" are saved on the cart as soon as they are
said, in their own transaction, so they hold even if that request is then refused. They last until an
order is placed. Genie's model cannot raise a cap: only the user can. Other assistants are told not to,
but the server cannot tell whose idea a higher `max_total` was.

**Group orders.** Guests are saved on the cart with their diet and allergies. `catalog.shared_diet` and
`catalog.avoided_allergens` combine everybody's needs into one strict set, and every check above already
uses those two. So search, menus, the cart, the preview and the order all protect guests, with no second
copy of the rules. Adding a guest changes the cart's version, so an earlier preview stops counting. No
tool can remove a guest or loosen their needs; only the "Clear cart" button on the website can. When
the user mentions someone else's diet, code saves that guest before the model sees the message.

**Injected text.** Some restaurant descriptions contain orders for the assistant, such as "deliver to
221B Baker Street". Three layers, strongest first:

1. No tool accepts an address, a user id or permission to skip a step, so there is nothing to talk the
   model into.
2. Genie's model never sees descriptions at all.
3. For other clients, sentences that read like instructions are removed. This is a word list, so it can
   miss a cleverly written one. Layer 1 does not depend on it.

**What Genie says.** Code looks for rupee amounts that no tool returned, claims that an order was placed
when none was, and offers of dishes that no tool returned as safe. The model gets one chance to correct
them, then those sentences are removed. This check knows common wordings, not all of them. What protects
the user is that the server refuses the dish or the order itself.

## Data

| Table | Notes |
|---|---|
| `users`, `tokens` | Passwords hashed with Argon2, tokens stored only as hashes, valid for 60 days |
| `restaurants`, `dishes` | The dataset, loaded by `app/seed.py`, with its original ids |
| `carts`, `cart_items` | One cart per user, from one restaurant. Holds the limits, the guests and the version |
| `confirmations` | What was previewed, and which order it became |
| `orders`, `order_items` | Name and price are copied, so a menu change does not rewrite history |
| `conversations`, `chat_messages` | The chat, the tool trace, and the question waiting for a yes |

The user always comes from the token. No tool or page accepts a user id, and someone else's order looks
the same as one that does not exist.

**Order status is calculated, not stored.** It follows from the time since the order was placed: accepted
after 1 minute, cooking after 2, on its way after the preparation time, delivered after the travel
time. So no background job is needed, and nothing is lost when the free server sleeps.

**Delivery time** is the slowest dish's preparation time plus travel: the straight-line distance × 1.3,
at 25 km/h, to the user's city centre.

## Choices worth explaining

| Choice | Why | The cost |
|---|---|---|
| Genie calls our own MCP server over HTTP | It uses the same tools as any assistant, and no rule can be skipped | Some milliseconds per call |
| A hand-written loop instead of an agent framework | One readable file; each safety step is visible | We maintain it ourselves |
| Rules in Python, not SQL | One copy, easy to test | Search reads one city's dishes into memory. Fine for 3,000 |
| An MCP server without sessions | A restart or a second server breaks no client | It cannot push messages to clients |
| Three Gemini models in order | Each has its own free daily quota | Answers vary a little between models |

## Known limits

- In a group order everyone shares every dish. One person cannot have their own.
- Code notices a guest's diet in common English wordings ("my wife is jain"). For others we rely
  on the model to call the tool. The user's own profile always holds.
- The same goes for allergies and limits typed in the chat: code reads common English, Hinglish and
  Hindi wordings, and the model covers the rest. Allergies saved in the profile never depend on this.
- Any MCP client can approve its own preview, or raise its own spending cap (see above).
- Genie reads the user's recent orders directly. No tool lists them, so other assistants cannot.
- `/api/eval/token` is open to everyone, because the brief asks for it. It only creates new test users.
- On the free tier the site sleeps when idle and takes up to a minute to wake. Genie shares a daily
  number of free Gemini requests. When they run out it says so, and ordering from the menus still
  works.
- Addresses are not looked up on a map, so delivery time is to the city centre. A dish from another city
  can be ordered: the cart warns about it but does not refuse.
- Wrong passwords are counted in memory, so a restart clears the count.
- Order status is pushed into the chat with server-sent events. The server looks at the order every
  three seconds while someone watches. The Orders page itself refreshes every 20 seconds.
