# Working instructions (reusable style guide)

Preferences of the project owner. Reuse this file in any project and any session.

## 1. Agent behavior
- **Simple, working code first.** Choose the easiest approach that works. No clever tricks.
- Do not add frameworks, layers, config or abstractions the requirement doesn't need.
- Prefer the standard library and tools already in the project over new dependencies.
- When a choice is open, pick a sensible default, state it in one line, and continue. Ask only if blocked.
- Verify before saying "done": run the tests or the app and report the real result, including failures.
- Keep explanations short and plain. Explain trade-offs honestly, including what is not done.

## 2. Commenting
- Comment **in detail, line by line where it helps**, as if explaining to a beginner.
- Start every file with a docstring: what the file is for and where it fits.
- Explain the *why* (the reason for a decision), not only the *what*.
- Use plain analogies where useful (e.g. "the Execution row is the save game").
- Keep comments updated when code changes.

## 3. Committing
- **Small steps.** One logical change per commit (one file or one feature piece).
- Run the tests before each commit when code changed.
- Short, imperative commit messages (e.g. `Add idempotency check to mock channel`).
- Never commit secrets (`.env`, API keys) or generated files (`.venv`, `*.db`, `__pycache__`).
- Push when asked. Never force-push.
