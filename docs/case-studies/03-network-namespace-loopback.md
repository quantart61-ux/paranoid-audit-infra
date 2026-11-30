# Case study 3: a network namespace does not reach the host's loopback

## Symptom
The first isolation design ran the vault assistant with `unshare -r -n opencode`, intending
"no internet, but the local model still works". On the test machine, inside that namespace:
`ip -brief addr` showed only `lo DOWN`, and `curl http://127.0.0.1:11434/api/tags` failed with
`Failed to connect ... after 0 ms` (curl exit 7). The same request on the host returned HTTP 200.

## Root cause
`127.0.0.1` is not one global address. Each network namespace has its own loopback interface,
and a new namespace starts with it down. The model server (Ollama) runs on Windows, outside
the Linux sandbox, so a process in an empty namespace has no path to it. The isolation was
correct and so complete that it also removed the one thing it was meant to allow.

## How it was found
By reasoning during a cross-review of the spec, not by running it: one reviewer noticed that
`unshare -n` creates a private loopback. It was measured on the real machine later, after the
design had already been replaced (see "What I did not do at the time").

## Fix
`bwrap --unshare-net` plus an explicit bridge: `socat` on the host listens on a Unix socket
that is bind-mounted into the sandbox, and a second `socat` inside the sandbox listens on
`127.0.0.1:11434` and forwards to that socket. Unix sockets are files, so they cross the
namespace boundary without giving the sandbox a network.
Measured inside `zone-a`: Ollama request returns HTTP 200; `https://example.com` fails with
curl exit 6 (name not resolved).

## What the measurement does and does not prove
- Proves: the old design cannot reach Ollama; the new design can; the new design cannot
  resolve names.
- Exit 6 alone is a DNS failure and does not prove there is no route to an IP address.
  That was tested separately: `curl http://1.1.1.1` inside zone-a returns exit 7 (could not
  connect), measured by `infra/isolation_tests.sh` (T3b).
- A first version of the credentials check (T5) failed because it tested "directory is
  empty" instead of "no credential file"; OpenCode had simply created `log` and a
  database there. It now checks for `auth*` files, which is still a proxy: a tool could
  store a key under another name.
- The bridge forwards the whole Ollama HTTP API, not only chat. A sandboxed process could call
  management endpoints such as pulling a model. This is listed as accepted residual risk.
- Same Linux user as the cloud zone; Ollama on Windows is not sandboxed; the hash of what
  crossed the bridge is not logged.

## What I did not do at the time
I did not reproduce the failure before replacing the design. The finding was correct, but it
was a prediction until it was measured later. The correct order is: reproduce, then fix.

## If I did it again
Write the isolation tests first (can reach the model, cannot resolve a name, cannot connect to
a raw IP) and run them against both designs, so the failure of the first one is a recorded
result rather than a story.

## Questions an interviewer could ask (answer in your own words)
1. Why can a process in a new network namespace not reach 127.0.0.1 on the host?
2. How does a Unix-socket bridge give access to one service without giving a network?
3. Your test showed curl exit 6. Why is that not enough to claim there is no route out?
