-- Draft: not a Docker or application migration. Use only an isolated fixture.
BEGIN;
SET LOCAL lock_timeout = '3s';
SET LOCAL statement_timeout = '3min';
DO $$
BEGIN
  IF current_setting('flygram.model_dedup_fixture', true) IS DISTINCT FROM 'synthetic-only'
     OR inet_server_addr() IS NOT NULL THEN
    RAISE EXCEPTION 'model-animation dedup draft requires an explicitly marked isolated local fixture';
  END IF;
END;
$$;

CREATE TABLE public.flygram_model_animation_payloads (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  animation_sha256 bytea NOT NULL CHECK (octet_length(animation_sha256) = 32),
  animation_json jsonb NOT NULL CHECK (jsonb_typeof(animation_json) = 'object'),
  UNIQUE (id, animation_sha256)
);
CREATE INDEX flygram_model_animation_payloads_digest_idx
  ON public.flygram_model_animation_payloads (animation_sha256);

CREATE FUNCTION public.flygram_guard_immutable_model_animation() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
BEGIN
  RAISE EXCEPTION 'shared model animation is immutable';
END;
$$;
CREATE TRIGGER flygram_model_animation_payload_immutable
  BEFORE UPDATE OR DELETE ON public.flygram_model_animation_payloads
  FOR EACH ROW EXECUTE FUNCTION public.flygram_guard_immutable_model_animation();

-- Preserve the original table, IDs, documents, and all existing ownership FKs.
ALTER TABLE public.star_gift_collectible_models
  ALTER COLUMN animation_json DROP NOT NULL,
  ADD COLUMN flygram_animation_id bigint,
  ADD CONSTRAINT flygram_model_animation_storage_check
    CHECK ((animation_json IS NULL) <> (flygram_animation_id IS NULL)),
  ADD CONSTRAINT flygram_model_animation_payload_fk
    FOREIGN KEY (flygram_animation_id, animation_sha256)
    REFERENCES public.flygram_model_animation_payloads (id, animation_sha256)
    ON DELETE RESTRICT ON UPDATE RESTRICT;

-- Used only by the explicitly locked, atomic fixture conversion. Allow exactly
-- one equivalent physical relocation, not any mutation of the model's identity,
-- ownership-relevant fields, document link, hash, or visible JSON.
CREATE FUNCTION public.flygram_guard_model_storage_move() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
DECLARE
  before_json jsonb;
  after_json jsonb;
BEGIN
  IF TG_OP <> 'UPDATE' THEN
    RAISE EXCEPTION 'only an equivalent model storage relocation is permitted';
  END IF;
  IF convert_to((to_jsonb(OLD) - ARRAY['animation_json','flygram_animation_id'])::text, 'UTF8')
       IS DISTINCT FROM convert_to((to_jsonb(NEW) - ARRAY['animation_json','flygram_animation_id'])::text, 'UTF8')
       OR (OLD.animation_json IS NULL) = (NEW.animation_json IS NULL) THEN
    RAISE EXCEPTION 'model storage move changed metadata or did not relocate';
  END IF;

  before_json := OLD.animation_json;
  IF before_json IS NULL THEN
    SELECT p.animation_json INTO STRICT before_json
      FROM public.flygram_model_animation_payloads p
      WHERE p.id = OLD.flygram_animation_id AND p.animation_sha256 = OLD.animation_sha256;
  END IF;
  after_json := NEW.animation_json;
  IF after_json IS NULL THEN
    SELECT p.animation_json INTO STRICT after_json
      FROM public.flygram_model_animation_payloads p
      WHERE p.id = NEW.flygram_animation_id AND p.animation_sha256 = NEW.animation_sha256;
  END IF;

  -- jsonb equality alone ignores distinctions such as 1 vs 1.0. Preserve
  -- every byte of the exact canonical text the former reader returned.
  IF before_json IS NULL OR after_json IS NULL OR
     convert_to(before_json::text, 'UTF8') <> convert_to(after_json::text, 'UTF8') THEN
    RAISE EXCEPTION 'model storage move changed canonical animation bytes';
  END IF;
  RETURN NEW;
END;
$$;
COMMIT;
