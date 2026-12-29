-- Recalculate the projection only. Keep all scores and adjustments.
WITH remapped AS (
    SELECT
        user_id,
        LEAST(500, GREATEST(0, FLOOR(SQRT(GREATEST(0, stars)::double precision / 25))))::integer AS level
    FROM public.account_rating
)
UPDATE public.account_rating AS r
SET level = m.level,
    current_level_stars = 25 * m.level * m.level,
    next_level_stars = CASE WHEN m.level >= 500 THEN NULL ELSE 25 * (m.level + 1) * (m.level + 1) END
FROM remapped AS m
WHERE r.user_id = m.user_id
  AND (r.level, r.current_level_stars, r.next_level_stars) IS DISTINCT FROM
      (m.level, 25 * m.level * m.level, CASE WHEN m.level >= 500 THEN NULL ELSE 25 * (m.level + 1) * (m.level + 1) END);
