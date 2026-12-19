"""Place the pinned bootstrap dump's seed between pre-data and post-data."""
import hashlib
from pathlib import Path

migration = Path("deploy/migrations/0001_init.up.sql")
original = migration.read_bytes()
if hashlib.sha256(original).hexdigest() != "bb06d9e353370146c25e9b3023ab86e3ca4a793be301dd85e12cde7574d25684":
    raise SystemExit("bootstrap seed patch requires revalidation against the new migration")
data = original.decode("utf-8")
post_data = "--\n-- Name: account_passwords account_passwords_pkey; Type: CONSTRAINT; Schema: public; Owner: -\n"
seed_heading = "-- ===================== Canonical seed data ====================="
before_seed = "SET session_replication_role = replica;\n"
after_seed = "SET session_replication_role = DEFAULT;\n"
for marker in (post_data, seed_heading, before_seed, after_seed):
    if data.count(marker) != 1:
        raise SystemExit("unexpected bootstrap seed marker")
pre, tail = data.split(post_data)
post, seed = tail.split(seed_heading)
seed = seed.split(before_seed, 1)[1].removesuffix(after_seed)
patched = pre + seed_heading + "\n-- Load canonical seed before creating post-data constraints and triggers.\n" + seed + "\n" + post_data + post
candidate = patched.encode("utf-8")
if hashlib.sha256(candidate).hexdigest() != "7a254e05a5e99718c6a28bdf5d2fff77cee48726c21143525f28f0b2aaabde73":
    raise SystemExit("modified bootstrap migration differs from validated bytes")
migration.write_bytes(candidate)
