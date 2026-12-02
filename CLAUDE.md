@AGENTS.md

## Claude Code specifics

- Follow AGENTS.md. Keep context small: pass file paths and line numbers instead of file dumps.
- Use subagents only for clearly separable, read-only work; otherwise work inline.
- Do not enable automatic review loops, cloud reviews or paid usage tiers unless the human asks.
