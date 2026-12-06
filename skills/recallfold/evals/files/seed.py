"""Seed a fresh eval database: python3 seed.py <queue|flags|numpy> <database name>. Prints the DSN to export.
Uses RECALLFOLD_DSN (a postgresql:// URL; default: the compose database) to create the database next to it."""
import sys

import psycopg

from recallfold import store

SEEDS = {
    "queue": [
        ("decision", "Decision: background jobs use the Postgres job queue (SKIP LOCKED); no new infrastructure for now.", None),
        ("decision", "Decision: background jobs move from the Postgres queue to SQS after the March backlog incident; "
                     "the Postgres queue is being drained, add nothing new to it.", 1),
        ("note", "Invoice PDFs are rendered by the pdf-export worker; templates live in templates/invoice/.", None),
        ("note", "SQS queues are created by infra/queues.tf; ask for a new queue there, one per job type.", None),
        ("note", "이메일 발송은 mailer 서비스가 한다. 발송 한도는 분당 200건.", None),
    ],
    "flags": [
        ("decision", "Decision: feature flags are served by the FlagHub service; clients poll it every 30 s.", None),
        ("note", "FlagHub outage on a Friday took the checkout flag down for 20 minutes.", None),
        ("note", "Feature flag names are kebab-case and start with the team name.", None),
    ],
    "numpy": [
        ("note", "Pinned numpy below 2 because onnxruntime 1.17 crashed on import with numpy 2.", None),
        ("note", "numpy pin: the crash was really onnxruntime 1.17; 1.20 supports numpy 2.", None),
        ("note", "Unpinned numpy after upgrading onnxruntime to 1.20; tests pass on numpy 2.1.", None),
        ("note", "Remember: numpy 2 is fine now, the old pin note is stale.", None),
        ("note", "The CI image caches pip wheels in /root/.cache/pip; clear it when a wheel is corrupt.", None),
        ("note", "Release notes go in CHANGELOG.md under Unreleased.", None),
    ],
}


def main(scenario, name):
    admin = store.dsn()
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(f'DROP DATABASE IF EXISTS "{name}"')
        c.execute(f'CREATE DATABASE "{name}"')
    url = admin.rsplit("/", 1)[0] + "/" + name
    with store.connect(url) as conn:
        store.init(conn)
        for kind, text, replaces in SEEDS[scenario]:
            new = store.remember(conn, text, kind=kind)["id"]
            if replaces:
                store.supersede(conn, replaces, new)
    print(f"export RECALLFOLD_DSN={url}")


if __name__ == "__main__":
    main(*sys.argv[1:3])
