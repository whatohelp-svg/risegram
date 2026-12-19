\set ON_ERROR_STOP on
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY;
SET LOCAL statement_timeout = '20s';
SET LOCAL lock_timeout = '2s';
SET LOCAL search_path = pg_catalog, public;

-- Output is one aggregate JSON document; no peer/user IDs or message contents.
WITH alias_hits AS (
 SELECT p.username_lower AS alias, c.id
 FROM public.peer_usernames p
 JOIN public.channels c ON c.id = p.peer_id AND NOT c.deleted
 WHERE p.peer_type = 'channel' AND p.active
   AND p.username_lower IN ('chat','group','rise_gram')
), alias_ids AS (
 SELECT
  count(*) FILTER (WHERE alias = 'chat') AS chat_hits,
  count(*) FILTER (WHERE alias = 'group') AS group_hits,
  count(*) FILTER (WHERE alias = 'rise_gram') AS news_hits,
  max(id) FILTER (WHERE alias = 'chat') AS chat_id,
  max(id) FILTER (WHERE alias = 'group') AS group_id,
  max(id) FILTER (WHERE alias = 'rise_gram') AS news_id
 FROM alias_hits
), kept_shape AS (
 SELECT a.*,
    a.chat_hits=1 AND a.group_hits=1 AND a.news_hits=1
    AND a.chat_id=a.group_id AND a.chat_id<>a.news_id
    AND EXISTS (SELECT FROM public.channels c
      WHERE c.id=a.chat_id AND c.megagroup AND NOT c.broadcast AND NOT c.monoforum AND NOT c.deleted)
    AND EXISTS (SELECT FROM public.channels c
      WHERE c.id=a.news_id AND c.broadcast AND NOT c.megagroup AND NOT c.monoforum AND NOT c.deleted)
      AS shape_ok
 FROM alias_ids a
), channel_live AS (
 SELECT m.channel_id, count(*) FILTER (WHERE m.id=1) AS genesis,
        count(*) FILTER (WHERE m.id>1) AS history,
        bool_or(COALESCE(m.discussion_channel_id,0)>0 OR COALESCE(m.discussion_message_id,0)>0) AS linked_messages,
        bool_or(COALESCE(m.saved_peer_id,0)>0) AS mono_messages,
        bool_or(m.action->>'Type' IN ('star_gift','star_gift_unique')
                OR m.action->>'type' IN ('star_gift','star_gift_unique')
                OR m.media->'service_action'->>'kind' IN ('star_gift','star_gift_unique')) AS gift_messages
 FROM public.channel_messages m WHERE NOT m.deleted GROUP BY m.channel_id
), channel_flags AS (
 SELECT c.id, c.id IN (k.chat_id,k.news_id) AS kept, c.creator_user_id,
        COALESCE(l.genesis,0) AS genesis, COALESCE(l.history,0) AS history,
        c.monoforum OR c.forum OR COALESCE(c.linked_chat_id,0)>0 OR COALESCE(c.linked_monoforum_id,0)>0
           OR COALESCE(c.linked_community_id,0)>0 OR COALESCE(l.linked_messages,false)
           OR COALESCE(l.mono_messages,false)
           OR EXISTS (SELECT FROM public.channels x WHERE NOT x.deleted AND x.id<>c.id
                      AND (x.linked_chat_id=c.id OR x.linked_monoforum_id=c.id))
           AS linked_or_special,
        COALESCE(l.gift_messages,false) OR EXISTS (SELECT FROM public.peer_star_gifts g
                     WHERE g.owner_peer_type='channel' AND g.owner_peer_id=c.id) AS gift_dependency,
        EXISTS (SELECT FROM public.scheduled_messages s
                 WHERE s.state IN ('pending','dispatching') AND
                      ((s.peer_type='channel' AND s.peer_id=c.id)
                       OR (s.send_as_peer_type='channel' AND s.send_as_peer_id=c.id))) AS scheduled_dependency,
        EXISTS (SELECT FROM public.peer_usernames p
                 WHERE p.peer_type='channel' AND p.peer_id=c.id AND p.collectible_id IS NOT NULL) AS collectible_name,
        EXISTS (SELECT FROM public.users u WHERE u.personal_channel_id=c.id) AS profile_channel,
        EXISTS (SELECT FROM public.users u WHERE u.id=c.creator_user_id
                 AND u.deleted_at IS NULL AND NOT u.is_bot AND NOT u.support AND u.id<>777000) AS creator_normal,
        EXISTS (SELECT FROM public.channel_members mm
                 WHERE mm.channel_id=c.id AND mm.user_id=c.creator_user_id
                   AND mm.role='creator' AND mm.status='active') AS creator_active
 FROM public.channels c CROSS JOIN kept_shape k
 LEFT JOIN channel_live l ON l.channel_id=c.id
 WHERE NOT c.deleted AND (k.shape_ok IS TRUE)
), channel_class AS (
 SELECT f.*, CASE
   WHEN linked_or_special THEN 'linked_or_special'
   WHEN gift_dependency THEN 'gift_dependency'
   WHEN scheduled_dependency THEN 'scheduled_dependency'
   WHEN NOT creator_active OR NOT creator_normal THEN 'creator_missing_or_protected'
   WHEN kept AND genesis<>1 THEN 'creation_marker_missing'
   WHEN NOT kept AND (collectible_name OR profile_channel) THEN 'collectible_or_profile_dependency'
   WHEN kept THEN 'kept_clear_review'
   ELSE 'other_close_review'
 END AS bucket
 FROM channel_flags f
), priv_pairs AS (
 SELECT least(b.owner_user_id,b.peer_id) AS lo, greatest(b.owner_user_id,b.peer_id) AS hi,
   count(*) FILTER (WHERE NOT b.deleted) AS visible_boxes,
   bool_or(b.owner_user_id=b.peer_id) AS saved_messages,
   bool_or(u.id IS NULL OR v.id IS NULL OR u.deleted_at IS NOT NULL OR v.deleted_at IS NOT NULL
      OR u.support OR v.support OR u.is_bot OR v.is_bot
      OR b.owner_user_id=777000 OR b.peer_id=777000
      OR COALESCE(b.media ? 'service_action',false)
      OR EXISTS (SELECT FROM public.login_code_message_deliveries lcd
                  WHERE lcd.user_id=b.owner_user_id AND lcd.message_box_id=b.box_id)) AS service_or_unknown,
   bool_or(EXISTS (SELECT FROM public.star_gift_user_message_refs g
                  WHERE g.owner_user_id=b.owner_user_id AND g.msg_id=b.box_id)
           OR EXISTS (SELECT FROM public.peer_star_gifts g
                     WHERE g.owner_peer_type='user' AND g.owner_peer_id=b.owner_user_id
                       AND (g.msg_id=b.box_id OR g.upgrade_msg_id=b.box_id))) AS gift_dependency
 FROM public.message_boxes b CROSS JOIN kept_shape k
 LEFT JOIN public.users u ON u.id=b.owner_user_id
 LEFT JOIN public.users v ON v.id=b.peer_id
 WHERE b.peer_type='user' AND k.shape_ok IS TRUE
 GROUP BY least(b.owner_user_id,b.peer_id), greatest(b.owner_user_id,b.peer_id)
 HAVING count(*) FILTER (WHERE NOT b.deleted)>0
), pending_dm AS (
 SELECT DISTINCT least(owner_user_id,peer_id) AS lo, greatest(owner_user_id,peer_id) AS hi
 FROM public.scheduled_messages
 WHERE peer_type='user' AND state IN ('pending','dispatching')
), priv_class AS (
 SELECT p.visible_boxes, CASE
   WHEN p.saved_messages THEN 'saved_messages'
   WHEN p.gift_dependency THEN 'gift_dependency'
   WHEN p.service_or_unknown THEN 'service_or_unknown'
   WHEN s.lo IS NOT NULL THEN 'scheduled_dependency'
   ELSE 'dm_both_boxes_review'
 END AS bucket FROM priv_pairs p LEFT JOIN pending_dm s ON s.lo=p.lo AND s.hi=p.hi
), channel_summary AS (
 SELECT bucket, jsonb_build_object(
   'kept_peers', count(*) FILTER (WHERE kept),
   'other_peers', count(*) FILTER (WHERE NOT kept),
   'visible_non_genesis_rows', sum(history),
   'kept_active_memberships', (SELECT count(*) FROM public.channel_members m
         JOIN channel_class z ON z.id=m.channel_id
         WHERE z.bucket=c.bucket AND z.kept AND m.status='active')
 ) AS aggregate FROM channel_class c GROUP BY bucket
), dm_summary AS (
 SELECT bucket, jsonb_build_object('pairs',count(*),'visible_mailbox_rows',sum(visible_boxes)) AS aggregate
 FROM priv_class GROUP BY bucket
)
SELECT jsonb_build_object(
 'schema',1,
 'mode','read_only_review_not_authorization',
 'scope',case when k.shape_ok IS TRUE then 'exact_kept_alias_shape' else 'stop_alias_shape_mismatch' end,
 'alias_resolution_counts',jsonb_build_object('chat',k.chat_hits,'group',k.group_hits,'rise_gram',k.news_hits),
 'channels', COALESCE((SELECT jsonb_object_agg(bucket,aggregate) FROM channel_summary),'{}'::jsonb),
 'private', COALESCE((SELECT jsonb_object_agg(d.bucket,d.aggregate) FROM dm_summary d),'{}'::jsonb),
 'requires_separate_asset_and_link_review',true,
 'write_authorized',false
) FROM kept_shape k;
ROLLBACK;
