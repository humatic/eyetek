# Security

## Reporting a vulnerability

Please report security problems privately, not in a public issue: use
[Report a vulnerability](https://github.com/humatic/eyetek/security/advisories/new)
on the repository's Security tab. Say what is affected (package and
version, or commit), how to reproduce it, and what it lets someone do.

You'll get a reply there. Once a fix is released, the advisory is
published, with credit to you if you'd like.

## Supported versions

Eyetek is before version 1.0: fixes go into the latest release only.

## What Eyetek exposes

Eyetek processes camera frames on your computer and doesn't send them
anywhere. Its server listens on `127.0.0.1` only, unless started with
`--public`, which opens the HTTP API (behind its token) and the read-only
event stream to the network. Anything that lets another computer or a
web page reach the server or its camera when it shouldn't, or run code
through it, is worth reporting.
