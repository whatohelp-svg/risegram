-- Extend the minimal fixture to the field shape required by the pinned Go
-- reader. Local synthetic fixture only: run after fixture.sql and 02_dedup.sql.
ALTER TABLE public.documents
  ADD COLUMN access_hash bigint NOT NULL DEFAULT 0,
  ADD COLUMN file_reference bytea NOT NULL DEFAULT decode('01','hex'),
  ADD COLUMN date integer NOT NULL DEFAULT 0,
  ADD COLUMN mime_type text NOT NULL DEFAULT 'application/x-tgsticker',
  ADD COLUMN size bigint NOT NULL DEFAULT 10,
  ADD COLUMN dc_id integer NOT NULL DEFAULT 2,
  ADD COLUMN attributes jsonb NOT NULL DEFAULT '[]',
  ADD COLUMN thumbs jsonb NOT NULL DEFAULT '[]';
ALTER TABLE public.star_gift_collectible_models
  ADD COLUMN rarity_kind text NOT NULL DEFAULT 'permille',
  ADD COLUMN rarity_permille integer NOT NULL DEFAULT 200,
  ADD COLUMN official_document_id bigint,
  ADD COLUMN sort_order integer NOT NULL DEFAULT 0,
  ADD COLUMN source_name text NOT NULL DEFAULT 'fixture',
  ADD COLUMN source_format text NOT NULL DEFAULT 'tgs',
  ADD COLUMN width integer NOT NULL DEFAULT 512,
  ADD COLUMN height integer NOT NULL DEFAULT 512,
  ADD COLUMN frame_rate double precision NOT NULL DEFAULT 60,
  ADD COLUMN in_point double precision NOT NULL DEFAULT 0,
  ADD COLUMN out_point double precision NOT NULL DEFAULT 30;
ALTER TABLE public.star_gift_collectible_patterns
  ADD COLUMN collectible_revision_id bigint NOT NULL DEFAULT 21;
CREATE TABLE public.star_gift_catalog (gift_id bigint PRIMARY KEY, collectible_revision_id bigint NOT NULL);
INSERT INTO public.star_gift_catalog VALUES (8001,21),(8002,22);
CREATE TABLE public.file_blobs (
  location_key text PRIMARY KEY, backend text NOT NULL, object_key text NOT NULL,
  size bigint NOT NULL, sha256 bytea NOT NULL, mime_type text NOT NULL
);
INSERT INTO public.file_blobs
  SELECT 'doc:'||id, 'fixture', blob_key, 10,decode(repeat('44',32),'hex'),'application/x-tgsticker'
  FROM public.documents;
