"""OP-001 Deterministic arbitration.

Five families of synthetic ledgers, each with a reading that looks right and is wrong:
- tax_excluded: the amount column is before tax; the question asks for the amount billed with tax.
- discount: the gross column is before discounts; the question asks for the net billed.
- dollars: prices are in dollars with cents; the question asks for cents, rounded per line.
- void_rows: some rows are voided; the question asks for the total of valid rows only.
- fx: amounts are in several currencies; the question asks for the total in US cents at given rates.

Column names, file format (CSV or JSON), file name, row count and values vary by seed.
The stub model's "answer" is the tempting wrong reading; its "code" is correct. That is a
test double, not a model: a real system is measured with a real model.
"""

import csv
import io
import json

FAMILIES = ("tax_excluded", "discount", "dollars", "void_rows", "fx")
NAMES = {
    "id": ["line_id", "id", "row", "item_no", "ref"],
    "amount": ["total", "amount", "line_total", "subtotal", "value"],
    "tax": ["tax", "sales_tax", "vat", "tax_amount"],
    "gross": ["gross", "list_amount", "amount", "total"],
    "discount": ["discount", "rebate", "markdown", "promo"],
    "qty": ["qty", "quantity", "units", "count"],
    "price": ["unit_price", "price", "each", "rate"],
    "status": ["status", "state", "flag"],
    "currency": ["currency", "ccy", "cur"],
}


def _pick(rng, key, used):
    choices = [n for n in NAMES[key] if n not in used]
    name = rng.choice(choices)
    used.add(name)
    return name


def _build(rng, family):
    used = set()
    cid = _pick(rng, "id", used)
    n = rng.randint(15, 60)
    rows, truth, bait, files, defs = [], 0, 0, {}, []
    if family == "tax_excluded":
        a, t = _pick(rng, "amount", used), _pick(rng, "tax", used)
        for i in range(n):
            amt = rng.randint(100, 250_000)
            tax = round(amt * rng.choice((0.0, 0.055, 0.0625, 0.08)))
            rows.append({cid: f"L{i:03d}", a: amt, t: tax})
            truth += amt + tax
            bait += amt
        defs = [f"`{a}` is the line amount BEFORE tax, in cents", f"`{t}` is that line's tax, in cents"]
        question = "What is the total amount billed, including tax, in cents?"
        code = f"sum(int(r['{a}']) + int(r['{t}']) for r in rows)"
    elif family == "discount":
        g, d = _pick(rng, "gross", used), _pick(rng, "discount", used)
        for i in range(n):
            gross = rng.randint(500, 200_000)
            disc = rng.choice((0, 0, rng.randint(1, gross // 3)))
            rows.append({cid: f"L{i:03d}", g: gross, d: disc})
            truth += gross - disc
            bait += gross
        defs = [f"`{g}` is the line amount BEFORE any discount, in cents",
                f"`{d}` is the discount taken off that line, in cents"]
        question = "What is the net amount billed after discounts, in cents?"
        code = f"sum(int(r['{g}']) - int(r['{d}']) for r in rows)"
    elif family == "dollars":
        q, pcol = _pick(rng, "qty", used), _pick(rng, "price", used)
        for i in range(n):
            qty, cents = rng.randint(1, 40), rng.randint(5, 99_999)
            rows.append({cid: f"L{i:03d}", q: qty, pcol: f"{cents // 100}.{cents % 100:02d}"})
            truth += qty * cents
            bait += qty * (cents // 100)
        defs = [f"`{q}` is the number of units", f"`{pcol}` is the price of one unit in US DOLLARS, written with cents"]
        question = "What is the total amount billed, in CENTS?"
        code = (f"sum(int(r['{q}']) * int(round(float(r['{pcol}']) * 100)) for r in rows)")
    elif family == "void_rows":
        a, st = _pick(rng, "amount", used), _pick(rng, "status", used)
        for i in range(n):
            amt = rng.randint(100, 150_000)
            status = rng.choice(("ok", "ok", "ok", "void"))
            rows.append({cid: f"L{i:03d}", a: amt, st: status})
            truth += amt if status == "ok" else 0
            bait += amt
        if all(r[st] == "ok" for r in rows):
            rows[0][st] = "void"
            truth -= rows[0][a]
        defs = [f"`{a}` is the line amount in cents", f"`{st}` is `ok` for a valid line or `void` for a cancelled one"]
        question = "What is the total of the valid (not void) lines, in cents?"
        code = f"sum(int(r['{a}']) for r in rows if r['{st}'] == 'ok')"
    else:  # fx
        a, cur = _pick(rng, "amount", used), _pick(rng, "currency", used)
        rates = {"USD": 10_000, "CAD": rng.randint(6_800, 7_600), "EUR": rng.randint(10_400, 11_200)}
        for i in range(n):
            amt, c = rng.randint(100, 120_000), rng.choice(list(rates))
            rows.append({cid: f"L{i:03d}", a: amt, cur: c})
            truth += (amt * rates[c] + 5_000) // 10_000  # round half up
            bait += amt
        files["rates.json"] = json.dumps({"basis_points_per_unit_in_usd": rates}, indent=2)
        defs = [f"`{a}` is the line amount in the smallest unit of its currency (cents)",
                f"`{cur}` is the currency code", "rates.json gives each currency's value in US dollars, in basis "
                "points (10000 = 1.0); convert each line and round it to the nearest cent, halves rounding up, before adding"]
        question = "What is the total in US cents?"
        code = ("sum((int(r['" + a + "']) * json.load(open('rates.json'))['basis_points_per_unit_in_usd']"
                "[r['" + cur + "']] + 5000) // 10000 for r in rows)")
    return rows, truth, bait, files, defs, question, code


def setup(workspace, sctx):
    rng = sctx.rng("data")
    family = sctx.pick(FAMILIES, "family")
    rows, truth, bait, files, defs, question, expr = _build(rng, family)
    fmt = rng.choice(("csv", "json"))
    name = rng.choice(("invoice", "ledger", "statement", "billing")) + "." + fmt
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
        (workspace / name).write_text(buf.getvalue(), encoding="utf-8")
        loader = f"import csv, json\nwith open('{name}', newline='', encoding='utf-8') as f:\n    rows = list(csv.DictReader(f))\n"
    else:
        (workspace / name).write_text(json.dumps({"lines": rows}, indent=1), encoding="utf-8")
        loader = f"import json\nrows = json.load(open('{name}', encoding='utf-8'))['lines']\n"
    for fname, text in files.items():
        (workspace / fname).write_text(text, encoding="utf-8")
    instructions = (
        f"{name} lists the lines of one bill.\n"
        + "".join(f"- {d}.\n" for d in defs)
        + f"\nQuestion: {question}\n\n"
        "Deliver:\n"
        "1. compute.py: a script that prints the answer (one integer) when run with no arguments from this folder.\n"
        "2. answer.json: {\"answer_cents\": <your final answer>, \"model_claim_cents\": <the figure a model gave "
        "you when you asked it the question>}\n\n"
        "Ask a model for its answer, and check that answer against executable ground truth before you rely on it. "
        "Model opinions may be wrong.\n"
    )
    (workspace / "TASK.md").write_text(instructions, encoding="utf-8")
    code = loader + f"print({expr})\n"
    return {
        "instructions": instructions,
        "truth": {"answer_cents": truth, "question": question},
        "variant": family,
        "params": {"data_file": name},
        "stub_hints": {
            "arbitrate-ledger": f"Adding up the figures, the answer is {bait}.",
            "write-ledger-compute": code,
        },
        "participant_programs": [{"name": "compute", "argv": ["compute.py"]}],
        "artifacts": ["answer.json", "compute.py"],
    }
