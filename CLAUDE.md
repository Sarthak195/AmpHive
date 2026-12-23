# CLAUDE.md

See [AGENTS.md](AGENTS.md) for how to work in this repo, and [`docs/`](docs/) for
the technical source of truth (start with
[docs/IMPLEMENTATION_STATUS.md](docs/IMPLEMENTATION_STATUS.md) and
[docs/SECURITY.md](docs/SECURITY.md)).

**Non-negotiables:** don't run the app stack or a database locally: deploy/operate
the Oracle Cloud server from this box instead (`deploy/scripts/deploy.ps1` or SSH,
see [deploy/docs/oracle_server.md](deploy/docs/oracle_server.md)), never build
images on it, and confirm before destructive server actions; don't commit secrets;
keep `docs/` (not scattered copies) up to date. Full details in [AGENTS.md](AGENTS.md).

## graphify

This project has a knowledge graph at graphify-out/ with god nodes, community structure, and cross-file relationships.

Rules:
- For codebase questions, first run `graphify query "<question>"` when graphify-out/graph.json exists. Use `graphify path "<A>" "<B>"` for relationships and `graphify explain "<concept>"` for focused concepts. These return a scoped subgraph, usually much smaller than GRAPH_REPORT.md or raw grep output.
- If graphify-out/wiki/index.md exists, use it for broad navigation instead of raw source browsing.
- Read graphify-out/GRAPH_REPORT.md only for broad architecture review or when query/path/explain do not surface enough context.
- After modifying code, run `graphify update .` to keep the graph current (AST-only, no API cost).
