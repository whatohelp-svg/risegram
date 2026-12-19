
CREATE TABLE public.users (
 id bigint PRIMARY KEY, deleted_at timestamptz, support boolean NOT NULL DEFAULT false,
 is_bot boolean NOT NULL DEFAULT false, personal_channel_id bigint NOT NULL DEFAULT 0
);
CREATE TABLE public.channels (
 id bigint PRIMARY KEY, creator_user_id bigint, deleted boolean NOT NULL DEFAULT false,
 megagroup boolean NOT NULL DEFAULT true, broadcast boolean NOT NULL DEFAULT false,
 monoforum boolean NOT NULL DEFAULT false, forum boolean NOT NULL DEFAULT false,
 linked_chat_id bigint NOT NULL DEFAULT 0, linked_monoforum_id bigint NOT NULL DEFAULT 0,
 linked_community_id bigint NOT NULL DEFAULT 0
);
CREATE TABLE public.peer_usernames (
 username_lower text, peer_type text DEFAULT 'channel', peer_id bigint, active boolean DEFAULT true, collectible_id bigint
);
CREATE TABLE public.channel_messages (
 channel_id bigint, id integer, deleted boolean NOT NULL DEFAULT false,
 discussion_channel_id bigint DEFAULT 0, discussion_message_id integer DEFAULT 0,
 saved_peer_id bigint DEFAULT 0, action jsonb DEFAULT '{}', media jsonb DEFAULT '{}'
);
CREATE TABLE public.channel_members (
 channel_id bigint, user_id bigint, role text, status text
);
CREATE TABLE public.peer_star_gifts (
 owner_peer_type text, owner_peer_id bigint, msg_id integer, upgrade_msg_id integer
);
CREATE TABLE public.scheduled_messages (
 owner_user_id bigint, peer_type text, peer_id bigint, send_as_peer_type text, send_as_peer_id bigint, state text
);
CREATE TABLE public.message_boxes (
 owner_user_id bigint, peer_type text, peer_id bigint, box_id integer, deleted boolean DEFAULT false, media jsonb DEFAULT '{}'
);
CREATE TABLE public.login_code_message_deliveries (
 user_id bigint, message_box_id integer
);
CREATE TABLE public.star_gift_user_message_refs (
 owner_user_id bigint, msg_id integer
);
INSERT INTO public.users(id) SELECT generate_series(1,10);
INSERT INTO public.users(id,is_bot) VALUES (777000,true), (11,true);
INSERT INTO public.channels(id,creator_user_id,megagroup,broadcast)
VALUES (101,1,true,false),(102,1,false,true),(103,1,true,false),(104,1,true,false),
       (105,1,true,false),(106,1,true,false),(107,11,true,false),(108,1,true,false);
INSERT INTO public.peer_usernames(username_lower,peer_id,active,collectible_id)
VALUES ('chat',101,true,NULL),('group',101,true,250),('rise_gram',102,true,NULL),('oldcollectible',106,true,251);
INSERT INTO public.channel_members(channel_id,user_id,role,status)
SELECT id,creator_user_id,'creator','active' FROM public.channels;
INSERT INTO public.channel_members VALUES (101,2,'admin','active'),(102,2,'participant','active'),
                                         (101,3,'participant','left');
INSERT INTO public.channel_messages(channel_id,id)
SELECT id,i FROM public.channels CROSS JOIN generate_series(1,3) i;
UPDATE public.channels SET linked_chat_id=104 WHERE id=108;
UPDATE public.channel_messages SET action='{"Type":"star_gift_unique"}' WHERE channel_id=105 AND id=2;
INSERT INTO public.message_boxes(owner_user_id,peer_type,peer_id,box_id)
VALUES (1,'user',2,21),(2,'user',1,22),(1,'user',1,25),(2,'user',3,31),
       (3,'user',2,32),(1,'user',777000,41),(4,'user',5,51),(7,'user',8,71),(1,'chat',10,91);
-- Also protect one pair when its gift-linked box is already soft-deleted.
INSERT INTO public.message_boxes(owner_user_id,peer_type,peer_id,box_id,deleted)
VALUES (7,'user',8,72,true);
INSERT INTO public.star_gift_user_message_refs VALUES (2,31),(7,72);
INSERT INTO public.login_code_message_deliveries VALUES (1,41);
INSERT INTO public.scheduled_messages VALUES (4,'user',5,'user',4,'pending');
