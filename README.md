# Immich Comparator

Current read-only review prototype for Immich duplicate groups (source revision [`65b0354`](https://github.com/adamrfreeman644/Immich-comparator/commit/65b035428d9d6bfe9d9b7b52d95697d776d5a277), including the validated timeline fallback for protected-album membership). Desktop and tablet portrait/landscape UI, independent image and metadata recommendations, protected album exclusions, category queues and persistent review plans.

## Unraid
Clone this repository, copy .env.example to .env, set the internal Immich URL, a read-only API key with duplicate, asset and album read permissions, and a strong comparator password. Run docker compose up -d --build. Open the Unraid host on port 8095. Basic authentication accepts any username and the configured password. Use only on a trusted LAN or behind HTTPS; do not expose directly to the internet.

## Safety and limitations
This version only reads Immich and saves plans to SQLite. It never changes metadata, resolves duplicates, or trashes assets. API compatibility must be tested against your installed version. A visual duplicate group is not proof of identical pixels. Exact classification requires a checksum returned by the API. Date recommendations are provisional; oldest plausible date is not necessarily correct. Album membership consolidation, embedded EXIF preservation, automatic video-equivalence checks, verified write operations, scheduling, and automatic deletion are not implemented. Protected albums must be selected before reviewing; inaccessible protected albums stop scanning. Do not treat saved plans as permission to delete files. No credentials belong in this public repository.

## Review workflow
Confirm protected albums (or explicitly confirm none) before approving any review plans. Visual matches display each candidate; exact checksum matches use one preview by default. Video candidates have independent playback and seek controls, streamed through the protected app with the same read-only API scopes. Filename, resolution, file size and duration are properties of the retained source, not transferable metadata. Metadata recommendations remain independent of the selected source. Changed duplicate groups automatically return to the queue rather than silently retaining a stale approval.

Run the isolated fixture tests with: python -m unittest -v test_comparator
The fixture test uses no Immich credentials, does not make network requests, and writes only to a temporary test database.

## Photo sharpness preference
When enabled in Rules, comparable photo previews are processed locally in the browser at equal dimensions. A relative edge/detail score may prefer a visibly sharper copy over the resolution/size default. Different framing/exposure, strong noise, low detail, ties or missing previews remain neutral. This is a conservative heuristic, not an original-file or identity guarantee; scores are relative within a group. Changing the retained copy manually overrides the suggestion, and independent metadata picks are unchanged. Already saved review plans are not changed. Sharpness is not applied to videos.

Run synthetic sharpness tests: node test_sharpness.js

Protected albums support both embedded asset lists and the current Immich read-only timeline API. Membership must agree with the album count and remain unchanged during the check; incomplete, duplicated, inaccessible or changing memberships stop scanning and plan approval.
