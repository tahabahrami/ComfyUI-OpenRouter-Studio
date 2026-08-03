# Security, billing, and recovery

OpenRouter Studio is built around a simple rule: the workflow should be shareable without sharing credentials, and an interruption should not cause a duplicate submission.

## Credential boundary

The API key is resolved in this order:

1. `OPENROUTER_API_KEY` in the ComfyUI process environment;
2. the private local credential saved by the localhost connection screen or terminal wizard; or
3. an owner-only shared credential file referenced by the terminal wizard.

The key is never a node input and never belongs in workflow JSON. `scripts/configure.py` uses hidden terminal input, atomically writes the credential file, and applies mode `0600` on macOS/Linux. The enclosing data directory is mode `0700`. Shared-file setup stores only an absolute path after verifying that the target is a regular, non-symlink file owned by the ComfyUI user with no group or world access.

The cross-platform `scripts/quick_setup.py` wizard uses the same secure configuration API. It does not accept the key as a command-line argument, because command lines may be exposed in shell history or process listings. Dependency installation receives an environment with `OPENROUTER_API_KEY` removed. Use `--dry-run` to inspect discovery and install actions without copying files, running pip, or requesting or storing a credential.

The first-run browser screen writes a credential only when ComfyUI is opened on an exact loopback address (`localhost`, `127.0.0.1`, or `::1`). Its mutation endpoint requires JSON, a dedicated setup header, a matching same-origin `Origin`, a loopback socket peer and host, and a small bounded body. It refuses implicit replacement and requires explicit confirmation before deletion. The response never contains the key. Environment-managed credentials cannot be replaced or removed from the browser.

This boundary prevents an ordinary remote web page or LAN view from changing the credential. It does not make untrusted ComfyUI custom nodes safe: custom nodes run code in the ComfyUI process, and frontend extensions share the ComfyUI origin. Install only node packs you trust. Use the terminal wizard when ComfyUI is hosted remotely.

OpenRouter Studio sends authenticated requests only to the fixed `https://openrouter.ai/api/v1` base URL. Optional app-title and referrer headers contain no credential.

## Why generation is not retried

OpenRouter does not document an idempotency key for the image or video generation endpoints. A timeout can therefore be ambiguous: the provider may have accepted work even though the client did not receive the response.

OpenRouter Studio submits a generation `POST` once. It never automatically retries that `POST`. Read-only model fetches, video status polling, and completed-media downloads can retry transient errors because they do not create new work.

An ambiguous submission should be investigated in OpenRouter before manually submitting again.

## Video job state

Video requests are asynchronous. The local ledger is written in stages:

```text
prepared → submitting → pending/processing → completed
              │                  ├─ failed/cancelled/expired
              │                  ├─ polling_timeout
              │                  ├─ polling_interrupted
              │                  └─ local_io_failed
              └─ submission_unknown
```

The exact status labels may include additional diagnostic states, but the recovery invariant is fixed: once OpenRouter returns a provider job ID, that ID is persisted before ordinary polling continues.

The ledger records:

- a local UUID;
- media type and model ID;
- provider job ID when known;
- SHA-256 hashes of the prompt and canonical request;
- a redacted request summary;
- timestamps and status;
- output path;
- estimated and actual cost when available;
- a concise error/recovery message.

It does not store raw prompt text or embedded reference-media bytes.

## Interrupt and cancel behavior

Stopping a ComfyUI queue or closing the application interrupts local polling. OpenRouter's currently published video API has no remote cancel endpoint. Consequently:

- the remote task may continue running;
- it may still be billed;
- stopping polling is not proof of cancellation;
- resubmitting can create and bill a duplicate video.

Use the resume/fetch node with the local or provider job ID. Resume performs status `GET` calls and downloads a completed result; it never calls the video-generation `POST`.

## Recovery checklist

If ComfyUI was interrupted:

1. Restart ComfyUI and do not queue a replacement generation.
2. Copy the local or provider job ID from the original Video node output or error message. If it is unavailable, open `<your ComfyUI URL>/openrouter_studio/jobs` for the read-only recent-jobs list; direct SQLite inspection is an advanced fallback.
3. Use the resume/fetch node.
4. If the provider still reports processing, allow polling to continue or resume again later.
5. If OpenRouter definitively reports failure, inspect the error and only then decide whether to submit a new attempt.

If no provider job ID was received and the submission status is ambiguous, inspect your OpenRouter activity/billing dashboard. A network timeout alone does not prove rejection.

## Privacy boundary

Reference images, audio, and videos are encoded locally and included when the corresponding generation node is queued. Prompt and workflow data are still visible to anyone who receives the workflow itself.

Studio's asset library is separate from the job ledger. Images, painted masks, and a small allowlisted metadata projection are stored below the owner-private ComfyUI user directory. Uploads are accepted only from the exact loopback ComfyUI origin with a dedicated mutation header; byte and pixel limits are enforced before storage, filenames are generated server-side, and public responses never include filesystem paths or free-form prompts. A saved workflow may contain an asset UUID, but not the media itself; another machine must import its own copy.

The local HTTP boundary protects against ordinary cross-site or LAN requests. It does not isolate one installed custom node from another: all trusted frontend extensions share the ComfyUI origin, and Python custom nodes run as the ComfyUI user.

OpenRouter's video-generation documentation states that video generation is not eligible for Zero Data Retention. Do not submit confidential, regulated, or client material unless your policy and OpenRouter/provider terms permit it.

## Backup and migration

Back up `jobs.sqlite3` if provider task recovery matters. To migrate the Studio library, copy `studio_assets.sqlite3` and the matching `studio_assets/` directory together while ComfyUI is stopped. Copying the ledger, asset store, and output files is sufficient for local history, but the API key should be reconfigured on the destination machine instead of copied casually.

SQLite uses write-ahead logging. When copying a live database, stop ComfyUI first or use a SQLite-aware backup method so the main database and WAL are consistent.

## Reporting a bug safely

Include:

- ComfyUI and OpenRouter Studio versions;
- model ID and provider route;
- redacted metadata or request hash;
- local/provider job ID only if you are comfortable sharing it;
- the exact error and whether submission was accepted.

Exclude:

- the API key or authorization header;
- credential-file contents;
- base64 reference data;
- private prompts or client media;
- a full ledger copied without review.
