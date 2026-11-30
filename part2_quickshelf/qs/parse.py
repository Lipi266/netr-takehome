"""Parsed layer: `results` rebuilt from accepted raw responses only. Rows are keyed by the store we
*asked for* (the ledger), never by what a response claims, and a response whose echo didn't match
was never accepted in the first place."""
import json


def rebuild(db):
    pages = db.q("SELECT p.store, p.keyword, p.day, p.page, p.raw_id, r.body FROM pages p "
                 "JOIN raw_responses r ON r.id = p.raw_id WHERE p.state = 'accepted'")
    n = 0
    with db.tx() as c:
        c.execute("DELETE FROM results")
        for p in pages:
            for row in json.loads(p["body"])["results"]:
                c.execute("INSERT INTO results VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                          (p["store"], p["keyword"], p["day"], row["position"], p["page"], row["product_id"],
                           row["title"], row["brand"], row["price"], row["mrp"], int(row["in_stock"]),
                           int(row["sponsored"]), p["raw_id"]))
                n += 1
    return n
