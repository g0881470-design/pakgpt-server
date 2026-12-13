"""Safe maths solver — PakGPT server (design §3.8).

Only arithmetic the pipeline can VERIFY is answered here: the expression
is parsed and computed, never guessed. Supported:
- plain arithmetic: 12 * 8, (15 + 5) / 4, 25% of 200, 2^3
- words: "plus", "minus", "times", "multiplied by", "divided by"
- simple linear equations: 2x + 3 = 7
Anything else returns None (the pipeline then answers honestly).
"""
import re

_ALLOWED = re.compile(r"^[0-9\.\+\-\*/\%\(\)\^ ]+$")


def _safe_eval(expr: str):
    expr = expr.replace("^", "**").replace(" ", "")
    if not _ALLOWED.match(expr) or "**" in expr and expr.count("**") > 1:
        return None
    if len(expr) > 60:
        return None
    try:
        # No names, no attribute access: only literals and operators.
        code = compile(expr, "<math>", "eval")
        for node in __import__("ast").walk(__import__("ast").parse(expr)):
            if isinstance(node, __import__("ast").Name):
                return None
        result = eval(code, {"__builtins__": {}}, {})
        if isinstance(result, (int, float)) and abs(result) < 10**15:
            return result
    except Exception:
        return None
    return None


def _fmt(n):
    if isinstance(n, float) and n.is_integer():
        return str(int(n))
    if isinstance(n, float):
        return f"{n:.4g}"
    return str(n)


def solve_structured(message: str):
    """Structured solve for the Reasoning stage (engine #4).

    Returns (kind, data) or None:
      ("percent", {"pct": str, "base": str, "result": str})
      ("equation", {"x": str})
      ("arithmetic", {"expr": str, "result": str})
    The strings are exactly what solve() used to return, so existing
    tests keep passing; the structure lets the Language stage render
    the result in the user's language instead of English only.
    """
    text = message.lower().strip()

    # "25% of 200" / "15 percent of 240"
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:%|percent)\s*of\s*(\d+(?:\.\d+)?)", text)
    if m:
        pct, base = float(m.group(1)), float(m.group(2))
        return ("percent", {"pct": _fmt(pct), "base": _fmt(base),
                            "result": _fmt(pct * base / 100)})

    # Linear equation: 2x + 3 = 7 / 3x - 5 = 10
    m = re.search(r"(-?\d*\.?\d*)\s*x\s*([\+\-])\s*(\d+(?:\.\d+)?)\s*=\s*(-?\d+(?:\.\d+)?)", text)
    if m:
        a = float(m.group(1)) if m.group(1) not in ("", "+", "-") else (1.0 if m.group(1) != "-" else -1.0)
        sign = 1 if m.group(2) == "+" else -1
        b = float(m.group(3)) * sign
        c = float(m.group(4))
        if a == 0:
            return None
        x = (c - b) / a
        return ("equation", {"x": _fmt(x)})

    # Word operators -> symbols.
    expr = text
    expr = re.sub(r"\bplus\b", "+", expr)
    expr = re.sub(r"\bminus\b", "-", expr)
    expr = re.sub(r"\btimes\b|\bmultiplied by\b", "*", expr)
    expr = re.sub(r"\bdivided by\b", "/", expr)
    expr = re.sub(r"\bwhat is\b|\bcalculate\b|\bsolve\b|\bequals?\b|\?", " ", expr)
    # Keep only a trailing arithmetic expression.
    m = re.search(r"([-0-9\.\+\*/\%\(\)\^ ]{3,})$", expr)
    if not m:
        return None
    candidate = m.group(1).strip()
    if not re.search(r"\d", candidate) or not re.search(r"[\+\-\*/\%\^]", candidate):
        return None
    result = _safe_eval(candidate)
    if result is None:
        return None
    return ("arithmetic", {"expr": candidate.strip(),
                           "result": _fmt(result)})


def solve(message: str):
    """Return the answer string for a maths question, or None."""
    solved = solve_structured(message)
    if not solved:
        return None
    kind, data = solved
    if kind == "percent":
        return f"{data['pct']}% of {data['base']} is {data['result']}."
    if kind == "equation":
        return f"x = {data['x']}."
    return f"{data['expr']} = {data['result']}."
