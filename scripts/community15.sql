-- One-off, fail closed on conflicting handles or changed peers. No membership backfill.
DO $community$
DECLARE
    creator bigint;
    item record;
    nft bigint;
BEGIN
    IF current_database() NOT IN ('flygram_fresh','flygram_fresh_test') THEN
        RAISE EXCEPTION 'unexpected realm';
    END IF;
    SELECT creator_user_id INTO STRICT creator FROM channels
      WHERE id=1 AND username='flygram' AND broadcast AND NOT megagroup AND NOT deleted AND NOT join_request FOR UPDATE;
    PERFORM 1 FROM channels WHERE id=2 AND creator_user_id=creator AND megagroup
      AND NOT broadcast AND NOT deleted AND NOT join_request AND username IS NULL AND title='chat' FOR UPDATE;
    IF NOT FOUND OR EXISTS(SELECT 1 FROM peer_usernames WHERE username_lower IN ('group','chat','devblog'))
      OR EXISTS(SELECT 1 FROM collectible_usernames WHERE username_lower IN ('group','chat','devblog'))
      OR EXISTS(SELECT 1 FROM users WHERE lower(username) IN ('group','chat','devblog')) THEN
        RAISE EXCEPTION 'community target changed or handle occupied';
    END IF;
    UPDATE users SET username='',updated_at=now()
        WHERE id=777000 AND phone='42777' AND lower(username) IN ('risegram','telegram','');
    IF NOT FOUND THEN RAISE EXCEPTION 'unexpected system identity'; END IF;
    DELETE FROM peer_usernames WHERE peer_type='user' AND peer_id=777000 AND editable
        AND collectible_id IS NULL AND username_lower IN ('risegram','telegram');
    UPDATE channels SET username='group',updated_at=now() WHERE id=2;
    INSERT INTO peer_usernames(username_lower,peer_type,peer_id,username,active,editable,sort_order)
        VALUES ('group','channel',2,'group',true,true,0);
    FOR item IN SELECT * FROM (VALUES (1,'devblog'),(2,'chat')) AS v(channel_id,alias) LOOP
        INSERT INTO collectible_usernames(username,username_lower,status,owner_peer_type,owner_peer_id,
           purchase_date,currency,amount,original_owner_peer_type,original_owner_peer_id,created_at,updated_at)
        VALUES(item.alias,item.alias,'owned','channel',item.channel_id,now(),'XTR',0,'channel',item.channel_id,now(),now())
        RETURNING id INTO nft;
        INSERT INTO peer_usernames(username_lower,peer_type,peer_id,username,active,editable,sort_order,collectible_id)
        VALUES(item.alias,'channel',item.channel_id,item.alias,true,false,1,nft);
        INSERT INTO channel_boost_slots(user_id,slot,peer_type,peer_id,assigned_at,expires_at,multiplier)
        VALUES (777000,item.channel_id,'channel',item.channel_id,extract(epoch from now())::int,0,100);
    END LOOP;
END $community$;
