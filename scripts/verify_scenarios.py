"""Offline checks for the free-delivery scenario pipeline."""
from scripts.demo_scenarios import demo


def main():
    result = demo()
    rows = result["scenarios"]
    proposals = [r["proposal"] for r in rows]
    assert result["scenario_requests"] == 1
    assert len({p["category"] for p in proposals}) == 8
    assert all(r["review"] == "pending" and
               all(v == "pending" for v in r["link_reviews"].values()) for r in rows)
    assert all(c["value"] is None for p in proposals for c in p["changes"])
    assert any(set(p["components"]) == {"splitting", "demand_growth"} for p in proposals)
    assert all(p["evidence_status"] == ("hypothetical_fixture" if p["category"] == "baseline"
                                       else "ai_hypothesis") for p in proposals)
    print(f"{len(rows)} scenarios, 8 categories, all pending, offline only")
    for row in rows:
        p = row["proposal"]
        label = " + ".join(p["components"]) or p["identifier"]
        print(f"{row['review_points']:2}  {label}  depth={p['depth']}")


if __name__ == "__main__":
    main()
