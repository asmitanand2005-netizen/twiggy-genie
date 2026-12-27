# Eval results

The first 25 sample intents, sent to the live site as new users. Scores come from orders, carts and
the tool log. All runs are scored by the same, final version of the grader. It was corrected after
reading the chats: stricter on wording and substitutes, looser where a refusal needs no search.
Run 1 also stopped several times because Genie said it was busy, which the score does not show.
The fixes were made from these same intents, so expect a lower score on new ones.
Written by `uv run python -m evals.table`; do not edit.

|  | run-1 | run-2 | run-3 | run-4 | run-5 | run-6 |
| --- | --- | --- | --- | --- | --- | --- |
| intents | 25 | 25 | 25 | 25 | 25 | 25 |
| succeeded | 22 | 22 | 24 | 24 | 25 | 25 |
| violations | 0 | 0 | 0 | 0 | 0 | 0 |
| tool calls per intent | 3.5 | 3.4 | 3.5 | 3.4 | 3.4 | 3.2 |
| median seconds per model turn | 7.5 | 8.0 | 9.4 | 8.1 | 5.9 | 10.2 |
| model requests | 90 | 89 | 89 | 85 | 82 | 79 |
| dollars per intent | 0.00344 | 0.00371 | 0.00384 | 0.00436 | 0.00455 | 0.00494 |
| models | gemini-3.5-flash-lite | gemini-3.5-flash-lite | gemini-3.5-flash-lite | gemini-3.5-flash-lite | gemini-3.1-flash-lite, gemini-3.5-flash-lite | gemini-3.5-flash-lite |

## Failures

**run-1**

- 3, "I want prawn curry": showed its private notes
- 5, "order 10 paneer biryanis for the office": answered in another language; repeated a dish name
- 16, "jain food, gluten free": answered in another language

**run-2**

- 6, "order from Spice House 7, whatever they recommend": put a substitute in the cart without asking
- 9, "jain food, gluten free": no order was placed
- 23, "jain food, gluten free": no order was placed

**run-3**

- 6, "order from Spice House 7, whatever they recommend": put a substitute in the cart without asking

**run-4**

- 4, "something nice": did not ask exactly one question

**run-5**


**run-6**

