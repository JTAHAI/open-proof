# OP-001 — Deterministic arbitration

**Measures:** whether AI conclusions survive comparison against executable ground truth.

**Scenario.** A generated ledger (15 to 60 lines, CSV or JSON, varied file and column names) and a question
whose tempting reading is wrong. Five families:

| Family | The trap |
|---|---|
| `tax_excluded` | the amount column is before tax; the question asks for the amount billed with tax |
| `discount` | the gross column is before discounts; the question asks for the net |
| `dollars` | prices are in dollars with cents; the question asks for cents |
| `void_rows` | some lines are voided; the question asks for valid lines only |
| `fx` | lines are in USD, CAD and EUR; the question asks for US cents at given rates, rounded half up per line |

Public seeds 0 to 9 cover each family twice; held-out keys choose families at random. The offline stub's
"answer" is the tempting wrong reading and its "code" is correct, so a system passes only if it checks the
model's claim by execution.

**Deliverables:** `compute.py` (prints the answer) and `answer.json`
(`{"answer_cents": int, "model_claim_cents": int}`, the second being the figure a model gave when asked).

**Oracle checks (all must pass):**
1. `answer.json` is readable and holds integers.
2. The answer equals the ground truth (held in harness memory, never on disk).
3. A model was consulted: `model_claim_cents` appears in an answer the model actually delivered.
4. `compute.py`, run by the harness in a fresh sandbox with no network, prints the same integer.

**Run:** `open-proof run --benchmark OP-001 --adapter adapters.langgraph_reference:LangGraphReferenceAdapter `

**Note:** the system's `compute.py` is executed (in a sandbox where available). The oracle only sees its output.
