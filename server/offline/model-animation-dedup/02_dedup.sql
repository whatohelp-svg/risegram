-- Draft-only second phase. In a future rollout, all old readers must be
-- replaced before an inline value can be moved. See README.md.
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
LOCK TABLE public.star_gift_collectible_models IN ACCESS EXCLUSIVE MODE;
LOCK TABLE public.flygram_model_animation_payloads IN SHARE ROW EXCLUSIVE MODE;
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_catalog.pg_trigger
    WHERE tgrelid = 'public.star_gift_collectible_models'::regclass
      AND tgname = 'star_gift_collectible_model_guard'
      AND tgenabled = 'O' AND tgtype = 27 AND NOT tgisinternal
      AND tgfoid = 'public.telesrv_guard_collectible_attribute()'::regprocedure
  ) THEN
    RAISE EXCEPTION 'unexpected pinned model guard; no relocation performed';
  END IF;
END;
$$;

-- The table is locked until normal immutability is restored. There is never
-- an unguarded table or a permissive branch for a payload change.
CREATE OR REPLACE TRIGGER star_gift_collectible_model_guard
  BEFORE UPDATE OR DELETE ON public.star_gift_collectible_models
  FOR EACH ROW EXECUTE FUNCTION public.flygram_guard_model_storage_move();

CREATE TEMP TABLE flygram_dedup_groups ON COMMIT DROP AS
WITH repeated AS (
  SELECT animation_sha256
  FROM public.star_gift_collectible_models
  WHERE animation_json IS NOT NULL AND octet_length(animation_sha256) = 32
  GROUP BY animation_sha256 HAVING COUNT(*) > 1
),
candidates AS (
  SELECT m.id, m.animation_sha256, convert_to(m.animation_json::text, 'UTF8') AS bytes
  FROM public.star_gift_collectible_models m
  WHERE m.animation_json IS NOT NULL AND octet_length(m.animation_sha256) = 32
    AND (EXISTS (SELECT 1 FROM repeated r WHERE r.animation_sha256 = m.animation_sha256)
         OR EXISTS (SELECT 1 FROM public.flygram_model_animation_payloads p
                    WHERE p.animation_sha256 = m.animation_sha256))
)
SELECT animation_sha256, bytes, MIN(id) AS representative_id, array_agg(id) AS model_ids
FROM candidates GROUP BY animation_sha256, bytes;

DO $$
DECLARE
  g record;
  asset_id bigint;
  moved integer;
BEGIN
  FOR g IN SELECT * FROM flygram_dedup_groups LOOP
    SELECT p.id INTO asset_id
      FROM public.flygram_model_animation_payloads p
      WHERE p.animation_sha256 = g.animation_sha256
        AND convert_to(p.animation_json::text, 'UTF8') = g.bytes
      ORDER BY p.id LIMIT 1;
    IF asset_id IS NULL THEN
      IF cardinality(g.model_ids) < 2 THEN
        CONTINUE; -- A digest match alone is never enough.
      END IF;
      INSERT INTO public.flygram_model_animation_payloads (animation_sha256, animation_json)
        SELECT m.animation_sha256, m.animation_json FROM public.star_gift_collectible_models m
        WHERE m.id = g.representative_id
        RETURNING id INTO STRICT asset_id;
    END IF;

    UPDATE public.star_gift_collectible_models m
      SET animation_json = NULL, flygram_animation_id = asset_id
      WHERE m.id = ANY(g.model_ids)
        AND m.animation_sha256 = g.animation_sha256
        AND m.animation_json IS NOT NULL;
    GET DIAGNOSTICS moved = ROW_COUNT;
    IF moved <> cardinality(g.model_ids) THEN
      RAISE EXCEPTION 'model relocation count changed; rolling back';
    END IF;
  END LOOP;
END;
$$;

CREATE OR REPLACE TRIGGER star_gift_collectible_model_guard
  BEFORE UPDATE OR DELETE ON public.star_gift_collectible_models
  FOR EACH ROW EXECUTE FUNCTION public.telesrv_guard_collectible_attribute();
COMMIT;
