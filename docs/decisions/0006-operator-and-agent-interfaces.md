# HEW-ADR-0006: Operator and agent interfaces

Date: 2026-11-28. Status: accepted by the owner on 2026-11-28. It closes HEW-D6. HEW-D10 (network identity) is unchanged. Validation: nothing here is implemented.

## Context

[HEW-ADR-0002](0002-development-model-and-priorities.md) puts the value-add interfaces first and asks that every surface be usable by an agent. The [interface sketches](../planning/05-interface-sketches.md) show what those surfaces might feel like. The architecture document warns that a command line, a browser, and an agent can issue competing commands through individually valid tools.

## Decision

1. **One set of domain handlers, several adapters.** The handlers live in `core` and apply the same validation, authorization, and ownership rules whatever the caller. The CLI, the HTTP API, and the MCP server call them. Surfaces may expose different subsets.
2. **The command line comes first.** The tool is `hewnity`, built with Typer. Every command supports `--json`, returns stable exit codes, and never prompts when its output is not a terminal.
3. **The HTTP API** is built with FastAPI and publishes OpenAPI. It streams operation progress and state. It binds to loopback by default.
4. **The agent surface is an MCP server.**
   - Its tools are generated from the capability registry and curated by an allow-list in the profile.
   - Each tool carries a safety class: free, preflight, confirm, or never.
   - A capability classed `never` is not generated as a tool at all.
   - The agent acts under a grant that an operator issues. It cannot arm, and it cannot widen its grant.
5. **The operator UI** is a single-page app in TypeScript with React and Vite. It talks only to the HTTP API, through a client generated from OpenAPI. Its first views are status, arm and disarm, jog, cancel, and the operation timeline.
6. **Access.** Loopback and one local operator principal to begin. Token authentication is required before the API binds to any other address.

Item 5 supersedes the research suggestion of a Python-only UI (NiceGUI) for the first version, because the owner prefers Node for front ends.

## Alternatives

| Alternative | Why not |
|---|---|
| A Python-only UI | Faster to start, but contradicts the owner's language policy and limits the UI later |
| Exposing the raw ROS graph to agents through an existing ROS MCP server | Useful as a development aid. As the robot's agent surface it has no safety classes and no grants |
| gRPC between surfaces and the supervisor | Stronger typing, but browsers and agents handle HTTP and JSON more easily |
| A generic `call(capability, args)` tool only | Smallest surface, but models choose better among a few well-described tools |

## Consequences

- The UI lane can start against the fake provider as soon as the OpenAPI document exists.
- The tool list an agent sees changes with the profile, so agent evaluations must record the profile revision.
- Three surfaces over one handler layer means a permission bug is fixed once.

## Revisit

Revisit the UI framework before the second UI view is built if the owner prefers another. Revisit the tool-generation rule if the sketches show that hand-written tool descriptions work noticeably better than generated ones.
