# Security policy

## Report a vulnerability privately

Please use [GitHub private vulnerability reporting](https://github.com/tahabahrami/ComfyUI-OpenRouter-Studio/security/advisories/new) for credential handling, request validation, local-route, dependency, or generation safety issues.

Do not open a public issue containing:

- an OpenRouter API key or authorization header;
- a Comfy Registry publishing token or GitHub token;
- credential-file contents or private filesystem paths;
- private prompts, reference media, or unreviewed ledger contents.

If private reporting is unavailable, open a public issue containing only a short request for a private contact channel. Do not include vulnerability details or secrets.

## Supported versions

Security fixes are applied to the latest published release. Update through ComfyUI Manager before reporting an issue that may already be fixed.

## Billing safety

Generation submissions are intentionally not retried automatically. Stopping local video polling does not cancel the remote provider task. Review [Security, billing, and recovery](docs/SECURITY_AND_RECOVERY.md) before reproducing an issue with a generation request.
