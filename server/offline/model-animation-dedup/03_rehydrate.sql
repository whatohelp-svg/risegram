-- Offline-only undo of the payload relocation; no model, ownership, or blob rows
-- deleted. Keep the dual-reader code until all model payloads are inline again.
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

UPDATE public.star_gift_collectible_models m
  SET animation_json = p.animation_json, flygram_animation_id = NULL
  FROM public.flygram_model_animation_payloads p
  WHERE p.id = m.flygram_animation_id AND p.animation_sha256 = m.animation_sha256;

DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM public.star_gift_collectible_models
    WHERE animation_json IS NULL OR flygram_animation_id IS NOT NULL
  ) THEN
    RAISE EXCEPTION 'model hydration incomplete; rolling back';
  END IF;
END;
$$;

CREATE OR REPLACE TRIGGER star_gift_collectible_model_guard
  BEFORE UPDATE OR DELETE ON public.star_gift_collectible_models
  FOR EACH ROW EXECUTE FUNCTION public.telesrv_guard_collectible_attribute();
COMMIT;
