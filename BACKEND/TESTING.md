# Running the EasyDoctor tests

Run these commands from the `BACKEND` folder, with the virtual environment active
(`venv\Scripts\activate` on Windows). The tests use a temporary PostgreSQL test
database (`test_<DB_NAME>`). Your real database is never touched.

## Test tags

| Tag | Tests | Why it is tagged |
|---|---|---|
| `concurrency` (also `slow`) | `appointments.tests.ConcurrentBookingTests` | Two threads book the same slot at the same moment using real database transactions, to prove only one booking succeeds. It needs a `TransactionTestCase`, which empties the database and restores it afterwards, instead of the quicker rollback used by every other test. |

Every other test is untagged and always runs.

## Commands

**Normal suite: everything except the concurrency test.** Use this while developing:

```
python manage.py test --exclude-tag=concurrency
```

**The concurrency test on its own:**

```
python manage.py test --tag=concurrency
```

**The complete suite, including the concurrency test.** Run this before merging or
deploying, and always after changing booking, availability slots or locking:

```
python manage.py test
```

Add `--durations 10` to any of these to list the 10 slowest tests.

The concurrency test is only ever left out on purpose, with `--exclude-tag`. It
is never skipped, and a plain `python manage.py test` always includes it.
