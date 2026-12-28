# Changelog

This file records user-visible repository releases. Release tags use semantic
versions.

## Unreleased

- Add `$page-to-stitch-screen` to turn an existing page into a Google Stitch screen with matching layout, copy, and colors. It exports the running page from a browser into one HTML file, compares the two, uploads the file through the Stitch API and checks the stored content; without an API key it uses the Stitch MCP tools.
- Add `$engineering-agent-kit` and five reusable Codex subagent templates; explicit project installation avoids unsupported automatic Plugin agent registration.
- Add `$claude-session-management` to rebuild Claude Code sessions into clean sessions with real lineage: inventory by lineage family, partition into material objectives, rebuild with carry summaries and side files into a staging root, install beside the sources, retire the sources through the Claude app, and move side files beside the session that uses them. It can also restore file checkpoints and move transcripts the app does not manage into their project. It ships in the `ronhuafeng-engineering` Plugin.

## 0.2.0 - 2026-10-08

- Package the engineering catalog as the `ronhuafeng-engineering` source plugin
  without copying or moving Skills.
- Develop and accept contributions directly in the public repository.
- Build standalone Skill runtimes through one source installation command.
- Verify installed runtimes on Linux and macOS; remove private snapshot export.

## 0.1.0 - 2026-09-06

- Publish the initial independent public release of the Skill catalog and its
  deterministic harnesses.
- License original repository content under Apache-2.0.
- Record the license and provenance of the bundled TLA+ Tools artifact.
