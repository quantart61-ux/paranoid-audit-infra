# Case study 7: a local model that answers but cannot work as an agent

## Context
Zone A runs Qwen3.5 9B through Ollama on a local GPU, with no network except a socket bridge to Ollama.

## Measurements
- First answer took about 43 s because of thinking mode.
- Ollama's /v1 endpoint ignores `num_ctx`; context is set with `OLLAMA_CONTEXT_LENGTH=8192`.
- `reasoning_effort: none` fixed the latency.
- OpenCode's agent loop in Zone A still looped afterward.

## Conclusion
Fast chat does not imply a usable agent. Zone A is kept for sensitive data and simple use; agent work goes to Zone B. I did not solve the loop and I do not claim to have.

## Interview Q&A
- **Why a sandbox with no network?** So sensitive code cannot leave even if the agent misbehaves. Proven by isolation tests T1, T3, T3b, T4, T5 (5/5 pass).
- **Was the local model a failure?** It was a measured limit, recorded, and shaped the design.
