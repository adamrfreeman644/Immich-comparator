# Immich Comparator

Early read-only review prototype for Immich duplicate groups. Desktop and tablet portrait/landscape UI, independent image and metadata recommendations, protected album exclusions, category queues and persistent review plans.

## Unraid
Clone this repository, copy .env.example to .env, set the internal Immich URL, a read-only API key with duplicate, asset and album read permissions, and a strong comparator password. Run docker compose up -d --build. Open the Unraid host on port 8095. Basic authentication accepts any username and the configured password. Use only on a trusted LAN or behind HTTPS; do not expose directly to the internet.

## Safety and limitations
This version only reads Immich and saves plans to SQLite. It never changes metadata, resolves duplicates, or trashes assets. API compatibility must be tested against your installed version. A visual duplicate group is not proof of identical pixels. Exact classification requires a checksum returned by the API. Date recommendations are provisional; oldest plausible date is not necessarily correct. Album membership consolidation, embedded EXIF preservation, video comparison, verified write operations, scheduling, and automatic deletion are not implemented. Protected albums must be selected before reviewing; inaccessible protected albums stop scanning. Do not treat saved plans as permission to delete files. No credentials belong in this public repository.
