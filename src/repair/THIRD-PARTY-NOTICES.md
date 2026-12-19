# Aether Repair third-party notices

Aether Repair includes the following third-party components:

- **Qwen2.5 0.5B Instruct (Q4_K_M)** model weights, from `Qwen/Qwen2.5-0.5B-Instruct-GGUF`
  at revision `9217f5db79a29953eb74d5343926648285ec7e67`. License: Apache-2.0.
  The weights are stored at `/usr/share/aether-repair/models/model.gguf`. Their
  SHA-256 is pinned in `model.json`.
- **llama.cpp** inference engine at commit
  `2145525a4081d66ff1a87cf43ef809f95a85ac0c`. License: MIT. The engine runs as
  the unprivileged `aether-repair` account and listens only on a Unix socket.

The AI model is only a planner. It receives no shell, no network and no user
files. Its reply is checked against the fixed action catalog and the detected
issues before any action runs.
