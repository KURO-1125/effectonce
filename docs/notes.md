# Session 1.1 note: why a lost receipt makes a retry pay twice

1. The agent asks for a ₹5,000 refund; the service commits it and then the response is lost, so the agent sees a timeout.
2. The agent cannot tell "never committed" from "committed, receipt lost", so it retries.
3. The retry uses a fresh idempotency key, the service treats it as a new refund, and a second ₹5,000 is committed.
4. The same fresh-key retry is why duplicate event delivery and stale reads also turn into double refunds.
5. Giving up instead of retrying is not a fix: after a timeout before commit, the refund the customer was owed never happens.
