# Security Policy

## Supported versions

| Version | Supported          |
| ------- | ------------------ |
| 0.3.x   | :white_check_mark: |
| < 0.3   | :x:                |

Only the latest minor release receives security fixes.

## Reporting a vulnerability

**Please do not report security vulnerabilities through public GitHub issues.**

Report them privately via GitHub's [private vulnerability reporting](https://github.com/nerd-smith/fastaxi/security/advisories/new),
or email the maintainer at the address listed in `pyproject.toml` (`authors`).

Please include:

- A description of the vulnerability and its impact.
- Steps to reproduce, ideally a minimal proof of concept.
- Affected versions.

You should receive an acknowledgment within a few days. We will coordinate a
fix and disclosure timeline with you, and credit you in the advisory unless
you prefer to stay anonymous.

## Scope notes

fastaxi generates command-line interfaces and structured output for AI agent
consumption. Issues of particular interest:

- Injection through generated help, error, or output rendering (e.g. TOON/CSV
  output escaping).
- Dependency injection (`Depends`) resolving user-controlled values into
  sensitive callables.
- Anything in `fastaxi.setup` or the generated skill files that could lead to
  code execution beyond the documented behavior.