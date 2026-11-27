"""
config.py - the few settings that control the background worker.
Kept in one place so they are easy to find and explain.
"""

# How often the worker looks for ready work when it has nothing to do.
POLL_INTERVAL_SECONDS = 1.0

# How long a worker "owns" an execution before others may take it over.
# Normal steps finish in milliseconds, so 30s is very generous.
LEASE_SECONDS = 30

# How many executions may run at the same time.
MAX_CONCURRENT_EXECUTIONS = 10
