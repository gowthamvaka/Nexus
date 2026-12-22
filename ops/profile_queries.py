"""Capture PostgreSQL query plans for an existing run using read-only SQL."""

import argparse
import json
import os

import psycopg2


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("run")
    args = parser.parse_args()
    queries = {
        "inventory": """select b.resource, sum(r.qty) from resource_buckets b
            left join reservations r on r.run_id=b.run_id and r.resource=b.resource
            where b.run_id=%s group by b.resource""",
        "events": """select * from events where run_id=%s and seq>0
            order by seq limit 100""",
        "reservations": """select * from reservations where run_id=%s
            and status='COMMITTED' order by bundle_id""",
    }
    with psycopg2.connect(os.environ["NEXUS_PROFILE_URL"]) as conn:
        conn.set_session(readonly=True)
        with conn.cursor() as cur:
            result = {}
            for name, query in queries.items():
                cur.execute(
                    "explain (analyze, buffers, format json) " + query, (args.run,)
                )
                result[name] = cur.fetchone()[0]
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
