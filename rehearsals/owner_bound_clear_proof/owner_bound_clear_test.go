package postgres

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"reflect"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"telesrv/internal/domain"
)

type ownerClearBinding struct {
	Peer, Actor int64
	Access     int64
	Cutoff,Pts,Visible int
}
type ownerClearReceipt struct {
	Digest string
	Deleted,Pts int
}

// TestFlyGramOwnerBoundClearAtomic uses native storage against an isolated
// database only. This is intentionally not integration code for any Router.
func TestFlyGramOwnerBoundClearAtomic(t *testing.T) {
	const dsn="postgres://rehearsal:fixture-only@127.0.0.1:5432/flygram_history_rehearsal_test?sslmode=disable"
	if os.Getenv("TELESRV_TEST_POSTGRES_DSN")!=dsn{t.Fatal("requires dedicated localhost fixture database")}
	pool:=testPool(t)
	ctx,cancel:=context.WithTimeout(context.Background(),2*time.Minute)
	defer cancel()
	var version int
	if err:=pool.QueryRow(ctx,"SELECT current_setting('server_version_num')::int").Scan(&version);err!=nil||version/10000!=18{t.Fatalf("requires PG18: %d %v",version,err)}
	// This receipt table exists only in the ephemeral test database, never as a
	// migration. Core storage and this receipt share the outer commit.
	if _,err:=pool.Exec(ctx,`CREATE TABLE fixture_owner_clear_receipts (
		command_key text PRIMARY KEY, digest text NOT NULL, approved_actor bigint NOT NULL,
		retained_peer bigint NOT NULL, cutoff integer NOT NULL,
		deleted_count integer NOT NULL, committed_pts integer NOT NULL
	)`);err!=nil{t.Fatal(err)}

	suffix:=randomSuffix(t)
	users:=NewUserStore(pool)
	owner:=createTestUser(t,ctx,users,"+1995"+suffix+"21","Fixture owner","")
	member:=createTestUser(t,ctx,users,"+1995"+suffix+"22","Fixture member","")
	c:=NewChannelStore(pool)
	now:=int(time.Now().Unix())
	create:=func(alias string) int64{
		x,err:=c.CreateChannel(ctx,domain.CreateChannelRequest{
			CreatorUserID:owner.ID,Title:"Synthetic "+alias,Megagroup:true,
			MemberUserIDs:[]int64{member.ID},Date:now,
		})
		if err!=nil{t.Fatal(err)}
		if _,err=c.UpdateUsername(ctx,domain.UpdateChannelUsernameRequest{UserID:owner.ID,ChannelID:x.Channel.ID,Username:alias});err!=nil{t.Fatal(err)}
		return x.Channel.ID
	}
	target, unrelated:=create("group"),create("immutablefixture"+suffix)
	names:=NewCollectibleUsernameStore(pool)
	if _,made,err:=names.MintCollectibleUsername(ctx,mintRequest("chat",
		domain.Peer{Type:domain.PeerTypeChannel,ID:target},""));err!=nil||!made{t.Fatalf("fixture alias: %v %v",made,err)}

	send:=func(store *ChannelStore, peer, randomID int64) (int,error){
		r,err:=store.SendChannelMessage(ctx,domain.SendChannelMessageRequest{
			UserID:owner.ID,ChannelID:peer,RandomID:randomID,Message:"synthetic",Date:now+1,
		})
		return r.Message.ID,err
	}
	for i:=int64(1);i<=3;i++{if _,err:=send(c,target,9000+i);err!=nil{t.Fatal(err)}}
	if _,err:=send(c,unrelated,9800);err!=nil{t.Fatal(err)}
	fixedIdentity:=func() string {
		var result string
		if err:=pool.QueryRow(ctx,`
SELECT jsonb_build_object(
 'id',c.id,'access',c.access_hash,'creator',c.creator_user_id,'deleted',c.deleted,
 'members',(SELECT jsonb_agg(jsonb_build_array(x.user_id,x.role,x.status,x.admin_rights) ORDER BY x.user_id)
   FROM channel_members x WHERE x.channel_id=c.id),
 'aliases',(SELECT jsonb_agg(jsonb_build_array(p.username_lower,p.active,p.editable,p.collectible_id) ORDER BY p.username_lower)
   FROM peer_usernames p WHERE p.peer_id=c.id AND p.peer_type='channel')
)::text FROM channels c WHERE c.id=$1`,target).Scan(&result);err!=nil{t.Fatal(err)}
		return result
	}

	seal:=func(b ownerClearBinding)string{
		raw,err:=json.Marshal(b)
		if err!=nil{t.Fatal(err)}
		h:=sha256.Sum256(append([]byte("flygram-synthetic-owner-clear-v1\x00"),raw...))
		return hex.EncodeToString(h[:])
	}
	resolve:=func(tx pgx.Tx,verifiedActor int64)(ownerClearBinding,error){
		// Fixed server-side aliases; no request field accepts a peer or selects another target.
		rows,err:=tx.Query(ctx,`SELECT username_lower,peer_id FROM peer_usernames
WHERE peer_type='channel' AND active AND username_lower IN ('chat','group')
ORDER BY username_lower FOR UPDATE`)
		if err!=nil{return ownerClearBinding{},err}
		aliases:=map[string]int64{}
		n:=0
		for rows.Next(){var name string;var peer int64;if err:=rows.Scan(&name,&peer);err!=nil{rows.Close();return ownerClearBinding{},err};aliases[name]=peer;n++}
		err=rows.Err();rows.Close()
		if err!=nil{return ownerClearBinding{},err}
		if n!=2||aliases["chat"]<=0||aliases["chat"]!=aliases["group"]{return ownerClearBinding{},errors.New("fixture alias mismatch")}
		b:=ownerClearBinding{Peer:aliases["chat"],Actor:verifiedActor}
		var creator int64
		var eligible bool
		if err:=tx.QueryRow(ctx,`SELECT creator_user_id,access_hash,top_message_id,pts,
NOT deleted AND megagroup AND NOT broadcast AND NOT monoforum AND NOT forum
AND linked_chat_id=0 AND linked_monoforum_id=0 AND linked_community_id=0
FROM channels WHERE id=$1 FOR UPDATE`,b.Peer).Scan(&creator,&b.Access,&b.Cutoff,&b.Pts,&eligible);err!=nil{return b,err}
		if !eligible||creator!=verifiedActor||verifiedActor<=0||b.Cutoff<=1{return b,errors.New("fixture creator or target not authorized")}
		var memberOK bool
		if err:=tx.QueryRow(ctx,`SELECT role='creator' AND status='active' FROM channel_members
WHERE channel_id=$1 AND user_id=$2 FOR UPDATE`,b.Peer,verifiedActor).Scan(&memberOK);err!=nil{return b,err}
		if !memberOK{return b,errors.New("fixture membership not authorized")}
		var genesis int
		var blocked bool
		if err:=tx.QueryRow(ctx,`SELECT
 (SELECT count(*) FROM channel_messages WHERE channel_id=$1 AND id=1 AND NOT deleted),
 (SELECT count(*) FROM channel_messages WHERE channel_id=$1 AND id>1 AND id<=$2 AND NOT deleted),
 EXISTS (SELECT FROM channels WHERE id<>$1 AND NOT deleted AND (linked_chat_id=$1 OR linked_monoforum_id=$1))
 OR EXISTS (SELECT FROM channel_messages WHERE channel_id=$1 AND NOT deleted AND
  (COALESCE(discussion_channel_id,0)>0 OR COALESCE(discussion_message_id,0)>0
   OR COALESCE(saved_peer_id,0)>0 OR action->>'Type' IN ('star_gift','star_gift_unique')
   OR media->'service_action'->>'kind' IN ('star_gift','star_gift_unique')))
 OR EXISTS (SELECT FROM peer_star_gifts WHERE owner_peer_type='channel' AND owner_peer_id=$1)
 OR EXISTS (SELECT FROM scheduled_messages WHERE state IN ('pending','dispatching') AND
        ((peer_type='channel' AND peer_id=$1) OR (send_as_peer_type='channel' AND send_as_peer_id=$1)))`,
			b.Peer,b.Cutoff).Scan(&genesis,&b.Visible,&blocked);err!=nil{return b,err}
		if genesis!=1||blocked||b.Visible<1||b.Visible>domain.MaxDeleteHistoryBatch{return b,errors.New("fixture dependencies or bound failed")}
		return b,nil
	}

	begin:=func()(pgx.Tx,error){
		tx,err:=pool.BeginTx(ctx,pgx.TxOptions{IsoLevel:pgx.Serializable})
		if err!=nil{return nil,err}
		if _,err=tx.Exec(ctx,"SET LOCAL lock_timeout='1200ms'");err!=nil{_ = tx.Rollback(ctx);return nil,err}
		return tx,nil
	}
	prepare:=func(actor int64) string{
		tx,err:=begin();if err!=nil{t.Fatal(err)}
		defer tx.Rollback(ctx)
		b,err:=resolve(tx,actor)
		if err!=nil{t.Fatal(err)}
		return seal(b)
	}
	run:=func(key,approval string,actor int64,beforeCommit func(),forceAbort bool)(ownerClearReceipt,error){
		var result ownerClearReceipt
		tx,err:=begin();if err!=nil{return result,err}
		defer tx.Rollback(ctx)
		var receiptActor int64
		err=tx.QueryRow(ctx,`SELECT digest,approved_actor,deleted_count,committed_pts FROM fixture_owner_clear_receipts WHERE command_key=$1`,key).
			Scan(&result.Digest,&receiptActor,&result.Deleted,&result.Pts)
		if err==nil{
			if approval!=result.Digest||actor!=receiptActor{return ownerClearReceipt{},errors.New("receipt identity conflict")}
			return result,nil
		}
		if !errors.Is(err,pgx.ErrNoRows){return result,err}
		bound,err:=resolve(tx,actor)
		if err!=nil{return result,err}
		if seal(bound)!=approval{return result,errors.New("fixture allocation or approval drift")}
		if beforeCommit!=nil{beforeCommit()}
		// A pgx.Tx-backed stock store opens a nested savepoint for native clear.
		r,err:=NewChannelStore(tx).DeleteChannelHistory(ctx,domain.DeleteChannelHistoryRequest{
			UserID:actor,ChannelID:bound.Peer,ForEveryone:true,MaxID:bound.Cutoff,Date:now+3,
		})
		if err!=nil{return result,err}
		if r.Offset!=0||len(r.DeletedIDs)!=bound.Visible||r.Channel.TopMessageID!=1||r.Event.Pts<=bound.Pts{
			return result,fmt.Errorf("fixture native outcome mismatch: offset=%d deleted=%d pts=%d",r.Offset,len(r.DeletedIDs),r.Event.Pts)
		}
		for _,id:=range r.DeletedIDs{if id<=1||id>bound.Cutoff{return result,errors.New("fixture native clear exceeded bound")}}
		result=ownerClearReceipt{approval,len(r.DeletedIDs),r.Event.Pts}
		if _,err=tx.Exec(ctx,`INSERT INTO fixture_owner_clear_receipts VALUES($1,$2,$3,$4,$5,$6,$7)`,
			key,approval,actor,bound.Peer,bound.Cutoff,result.Deleted,result.Pts);err!=nil{return result,err}
		if forceAbort{return ownerClearReceipt{},errors.New("simulated receipt/commit crash")}
		if err=tx.Commit(ctx);err!=nil{return ownerClearReceipt{},err}
		return result,nil
	}

	approval0:=prepare(owner.ID)
	if _,err:=run("wrong-owner",approval0,member.ID,nil,false);err==nil{t.Fatal("non-owner executed command")}
	if _,err:=send(c,target,9004);err!=nil{t.Fatal(err)}
	if _,err:=run("stale",approval0,owner.ID,nil,false);err==nil{t.Fatal("new arrival did not invalidate approval")}
	approval:=prepare(owner.ID)
	beforeIdentity:=fixedIdentity()
	baseline:=func(peer int64) int{
		var count int
		if err:=pool.QueryRow(ctx,"SELECT count(*) FROM channel_messages WHERE channel_id=$1 AND NOT deleted",peer).Scan(&count);err!=nil{t.Fatal(err)}
		return count
	}
	eventCount:=func() int{
		var count int
		if err:=pool.QueryRow(ctx,"SELECT count(*) FROM channel_update_events WHERE channel_id=$1 AND event_type='delete_channel_messages'",target).Scan(&count);err!=nil{t.Fatal(err)}
		return count
	}
	before,untouched:=baseline(target),baseline(unrelated)
	beforeEvents:=eventCount()
	if _,err:=run("confirmed-test",approval,owner.ID,nil,true);err==nil{t.Fatal("forced crash should roll back everything")}
	var receipts int
	if err:=pool.QueryRow(ctx,"SELECT count(*) FROM fixture_owner_clear_receipts").Scan(&receipts);err!=nil||receipts!=0||baseline(target)!=before||eventCount()!=beforeEvents{
		t.Fatalf("outer rollback did not preserve history or receipt atomicity: receipts=%d err=%v",receipts,err)
	}

	blockedWriter:=func(try func(*ChannelStore)error){
		tx,err:=pool.Begin(ctx)
		if err!=nil{t.Fatal(err)}
		defer tx.Rollback(ctx)
		if _,err=tx.Exec(ctx,"SET LOCAL lock_timeout='100ms'");err!=nil{t.Fatal(err)}
		err=try(NewChannelStore(tx))
		var pgErr *pgconn.PgError
		if !errors.As(err,&pgErr)||pgErr.Code!="55P03"{t.Fatalf("native concurrent writer escaped fixture fences: %v",err)}
	}
	r,err:=run("confirmed-test",approval,owner.ID,func(){
		blockedWriter(func(store *ChannelStore)error{_,err:=send(store,target,9007);return err})
		blockedWriter(func(store *ChannelStore)error{
			_,err:=store.UpdateUsername(ctx,domain.UpdateChannelUsernameRequest{UserID:owner.ID,ChannelID:target,Username:"latealias"+suffix})
			return err
		})
	},false)
	if err!=nil||r.Deleted!=before-1||baseline(target)!=1||baseline(unrelated)!=untouched||fixedIdentity()!=beforeIdentity||eventCount()!=beforeEvents+1{
		t.Fatalf("native confirmed fixture diverged: receipt=%+v err=%v",r,err)
	}
	// A legitimate later message after our commit is not part of this command.
	if _,err:=send(c,target,9008);err!=nil{t.Fatal(err)}
	again,err:=run("confirmed-test",approval,owner.ID,nil,false)
	if err!=nil||!reflect.DeepEqual(r,again)||baseline(target)!=2||eventCount()!=beforeEvents+1{
		t.Fatalf("idempotent fixture replay touched newer history: receipt=%+v err=%v",again,err)
	}
	if _,err:=run("confirmed-test","wrong-seal",owner.ID,nil,false);err==nil{t.Fatal("conflicting replay accepted")}
	t.Log("bounded native clear and receipt rolled back together, native sends and alias drift fenced, replay preserved new messages")
}
