"""Conservative, local evidence checks. Matching text cannot establish business meaning."""
import re
from decimal import Decimal

from domino.validation import InvalidOutput

# Keep grouped digits together, split prose at clause boundaries, and reject
# partial numbers (including fragments of malformed grouping or scientific notation).
CLAUSE = re.compile(r"[,](?!\d)|[.;](?!\d)|!(?!=)|[?\n]|\b(?:and|but|while)\b", re.I)
NUMBER = re.compile(
    r"(?<![\w.,+\-])([+\-]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+))"
    r"(?![\w.,])\s*(%|percent\b)?", re.I)
COMPARISONS = {
    ">=": r">=|≥|\bat least\b|\bminimum\b|\bno less than\b|\bnot less than\b",
    "<=": r"<=|≤|\bat most\b|\bmaximum\b|\bno more than\b|\bnot exceed\b|\bup to\b",
    "!=": r"!=|≠|\bnot equal\b",
    "==": r"==?|\bexactly\b|\bequals?\b",
    ">": r">|\bmore than\b|\bgreater than\b|\babove\b",
    "<": r"<|\bless than\b|\bbelow\b",
}
GENERIC = set("a an the of for is in to per at total average monthly weekly daily annual "
              "minimum maximum number rate amount quantity target value original".split())


def words(text):
    tokens = re.findall(r"[^\W\d_]+", text.casefold())
    return {re.sub(r"(?:ied|ancy|s)$", "", w) for w in tokens if w not in GENERIC}


def mentions(brief):
    # A title or an unrelated amount elsewhere cannot vouch for a numeric field.
    for key in ("decision", "objective", "context"):
        for clause in CLAUSE.split(brief.get(key) or ""):
            matches = list(NUMBER.finditer(clause))
            for j, match in enumerate(matches):
                digits, percent = match.groups()
                n = Decimal(digits.replace(",", ""))
                start = matches[j-1].end() if j else 0
                # Do not let two nearby numbers borrow each other's labels.
                end = match.end() if len(matches) > 1 else len(clause)
                context = clause[start:end].casefold()
                operator = next((op for op, pattern in COMPARISONS.items()
                                 if re.search(pattern, context)), None)
                yield n / 100 if percent else n, context, bool(percent), operator


def matches_unit(context, percent, unit):
    if percent:
        return unit in ("ratio", "fraction")
    if re.search(r"\binr\b|₹|\brupees?\b", context):
        if unit.split("/")[0] != "INR":
            return False
        per = re.search(r"\bper\s+([a-z]+)", context)
        if per:
            expected = per[1].removesuffix("s")
            if expected == "item":
                expected = "unit"
            return "/" in unit and unit.split("/")[1].casefold().removesuffix("s") == expected
        return unit == "INR"
    return True


def check_numbers(brief, suggestions):
    evidence = list(mentions(brief))
    for index, item in enumerate(suggestions):
        if item.value is None:
            continue
        path = f"$.suggestions[{index}]"
        candidates = [entry for entry in evidence if entry[0] == Decimal(str(item.value))]
        if not candidates:
            raise InvalidOutput("reference", path+".value", "number_not_in_brief")
        anchors = words(item.name)
        # Allow ordinary inflections such as occupied / occupancy. Require a
        # meaningful label in the same clause, never the provider's own detail.
        linked = []
        for _, context, percent, op in candidates:
            tokens = words(context)
            if anchors and anchors <= tokens:
                linked.append((context, percent, op))
        if not linked:
            raise InvalidOutput("reference", path+".value", "number_not_linked_to_metric")
        matching = [(text, pct) for text, pct, op in linked if op == item.operator]
        if not matching:
            field = "operator" if item.kind == "requirement" else "value"
            raise InvalidOutput("reference", path+"."+field, "comparison_not_supported_by_brief")
        if not any(matches_unit(text, pct, item.unit) for text, pct in matching):
            raise InvalidOutput("reference", path+".unit", "unit_conflicts_with_brief")
