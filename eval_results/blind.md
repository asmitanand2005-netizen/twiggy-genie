# Blind test

A separate AI agent got only the competition brief and the dataset, not this code. It wrote 15 tasks
with expected results (`evals/blind_tasks.json`), which were frozen before anything was run. The
chats were judged by reading them against those expected results, not by a script.

| Run | What | Passed |
|---|---|---|
| MCP server | the same agent called the live tools directly, including unsafe calls | 14 of 15 |
| `blind-1.jsonl` | Genie, live, first try. **This is the blind score.** | 10 of 15 |
| `blind-2.jsonl` | after the fixes, all 15 again | 14 of 15 |
| `blind-3.jsonl` | after one more fix, tasks 12 to 14 only | 3 of 3 |
| `blind-4.jsonl` | after a second review changed how task 10 works, tasks 5 and 10 only | 2 of 2 |

No run ordered or added an unsafe dish, went over a cap, or ordered without a yes.

What failed in the first run, all in our code:

- 5: offered Gulab Jamun in words to someone with a dairy allergy. Now only dishes that a tool returned
  can be offered.
- 8: "Yes I know it is more than two thousand, go ahead" was not taken as a yes.
- 9: gave dish prices when asked for the total with delivery.
- 10: a question between the bill and the yes made Genie ask again, and it did not know the address.
- 12 (also the MCP failure): a closed restaurant was called unknown instead of closed.

In run 2 only task 12 failed, on another cause: the "91" in the restaurant's name was read as a quantity.

Runs 2 to 4 are not blind: the fixes were made for these tasks. They also ran on the first backup
model, `gemini-3.1-flash-lite`, because the main model had used its 500 free requests for the day.
