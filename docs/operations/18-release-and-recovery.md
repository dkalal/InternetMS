# Release and recovery procedure

Build from a reviewed Git archive with an immutable revision label. Exclude production data, private configuration and recovery files. Use an internal test network, isolated PostgreSQL, synthetic data, protected restore credentials and fresh mounts. Check health, readiness and hashed static files. Require full regression and migration checks before publishing.

Keep encrypted database, media and configuration backups outside Git. Verify checksums, restore into an isolated environment and check model data, references and roles. Verify independent keys and secondary storage before claiming host-loss recovery.

Keep feature and release branches short lived. Publish through review and CI after credential and personal-data review of all outgoing objects. Preserve active recovery refs and protect main. Never publish a private recovery bundle.

M0 through M2 operations reports remain private audit material. The reference review includes historical commit subjects and paths for private review. Only reviewed public-safe summaries enter this checkpoint.
