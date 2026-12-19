package postgres

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"os"
	"reflect"
	"testing"
	"time"

	"telesrv/internal/domain"
)

type fixtureScope struct {
	Kind                 string
	Owner, Peer          int64
	Cutoff               int
	ProtectedFingerprint string
}

type fixtureSealed struct {
	Version int
	Scopes  []fixtureScope
	Digest  string
}

// These types belong to the synthetic Go test only. Nothing is imported into a
// server build or wired to an operator endpoint. The digest is not an approval.
func fixtureSeal(t *testing.T, scopes []fixtureScope) fixtureSealed {
	t.Helper()
	body, err := json.Marshal(scopes)
	if err != nil { t.Fatal(err) }
	digest := sha256.Sum256(append([]byte("flygram-rehearsal-v1\x00"),body...))
	return fixtureSealed{1,append([]fixtureScope(nil),scopes...),hex.EncodeToString(digest[:])}
}

func TestFlyGramSealedHistoryReplayPG18(t *testing.T) {
	const dsn = "postgres://rehearsal:fixture-only@127.0.0.1:5432/flygram_history_rehearsal_test?sslmode=disable"
	if os.Getenv("TELESRV_TEST_POSTGRES_DSN") != dsn {
		t.Fatal("requires dedicated localhost fixture PostgreSQL")
	}
	pool := testPool(t)
	ctx,cancel:=context.WithTimeout(context.Background(),time.Minute)
	defer cancel()
	var pgVersion int
	if err := pool.QueryRow(ctx,"SELECT current_setting('server_version_num')::int").Scan(&pgVersion); err != nil || pgVersion/10000 != 18 {
		t.Fatalf("requires PostgreSQL 18: found %d err=%v",pgVersion,err)
	}
	suffix:=randomSuffix(t)
	u:=NewUserStore(pool)
	owner:=createTestUser(t,ctx,u,"+1996"+suffix+"11","Sealed owner","")
	member:=createTestUser(t,ctx,u,"+1996"+suffix+"12","Sealed member","")
	users:=[]int64{owner.ID,member.ID}
	c:=NewChannelStore(pool)
	m:=NewMessageStore(pool)
	events:=NewUpdateEventStore(pool)
	names:=NewCollectibleUsernameStore(pool)
	const when=1700001700

	channel := func(alias string, broadcast bool) int64 {
		r,err:=c.CreateChannel(ctx,domain.CreateChannelRequest{
			CreatorUserID:owner.ID,Title:"Fictional "+alias,Broadcast:broadcast,Megagroup:!broadcast,
			MemberUserIDs:[]int64{member.ID},Date:when,
		})
		if err!=nil {t.Fatal(err)}
		if _,err=c.UpdateUsername(ctx,domain.UpdateChannelUsernameRequest{
			UserID:owner.ID,ChannelID:r.Channel.ID,Username:alias,
		});err!=nil {t.Fatal(err)}
		return r.Channel.ID
	}
	group,news:=channel("group",false),channel("rise_gram",true)
	if _,made,err:=names.MintCollectibleUsername(ctx,
		mintRequest("chat",domain.Peer{Type:domain.PeerTypeChannel,ID:group},""));err!=nil||!made {
		t.Fatalf("fixture second alias not attached: made=%v err=%v",made,err)
	}

	channelSend:=func(id int64,n int64,date int) int {
		r,err:=c.SendChannelMessage(ctx,domain.SendChannelMessageRequest{
			UserID:owner.ID,ChannelID:id,RandomID:n,Message:"synthetic channel fixture",Date:date,
		})
		if err!=nil {t.Fatal(err)}
		return r.Message.ID
	}
	privateSend:=func(n int64,date int)(int,int){
		r,err:=m.SendPrivateText(ctx,domain.SendPrivateTextRequest{
			SenderUserID:owner.ID,RecipientUserID:member.ID,RandomID:n,Message:"synthetic private fixture",Date:date,
		})
		if err!=nil {t.Fatal(err)}
		return r.SenderMessage.ID,r.RecipientMessage.ID
	}
	groupCut,newsCut:=channelSend(group,71,when+2),channelSend(news,72,when+2)
	privateSend(80,when+2)

	// Scope fingerprint includes both private boxes and their durable PTS, or the
	// channel identity, all retained roles and aliases, top and channel PTS.
	// The test only inspects IDs/state that it just allocated.
	fingerprint:=func(kind string,peer int64) string{
		var result string
		var err error
		if kind=="kept_channel"{
			err=pool.QueryRow(ctx,fixtureChannelStateSQL,peer).Scan(&result)
		} else {
			err=pool.QueryRow(ctx,fixtureDMStateSQL,owner.ID,peer).Scan(&result)
		}
		if err!=nil {t.Fatalf("snapshot %s: %v",kind,err)}
		return result
	}
	seal:=func() fixtureSealed{
		return fixtureSeal(t,[]fixtureScope{
			{"kept_channel",owner.ID,group,groupCut,fingerprint("kept_channel",group)},
			{"kept_channel",owner.ID,news,newsCut,fingerprint("kept_channel",news)},
			{"private_pair",owner.ID,member.ID,when+2,fingerprint("private_pair",member.ID)},
		})
	}
	validate:=func(s fixtureSealed,memo map[int]string)error{
		if s.Version!=1||len(s.Scopes)!=3||fixtureSeal(t,s.Scopes).Digest!=s.Digest{
			return errors.New("sealed fixture changed")
		}
		want:=[]fixtureScope{{Kind:"kept_channel",Owner:owner.ID,Peer:group,Cutoff:groupCut},
			{Kind:"kept_channel",Owner:owner.ID,Peer:news,Cutoff:newsCut},
			{Kind:"private_pair",Owner:owner.ID,Peer:member.ID,Cutoff:when+2}}
		for i,x:=range s.Scopes{
			if x.Kind!=want[i].Kind||x.Owner!=want[i].Owner||x.Peer!=want[i].Peer||x.Cutoff!=want[i].Cutoff||x.Cutoff<=0{
				return errors.New("unauthorized fixture scope")
			}
			state:=x.ProtectedFingerprint
			if receipt,ok:=memo[i];ok{state=receipt}
			if state!=fingerprint(x.Kind,x.Peer){return errors.New("fixture scope drift; stop")}
		}
		return nil
	}

	initial:=seal()
	tampered:=fixtureSeal(t,initial.Scopes)
	tampered.Scopes[1].Peer=group
	if err:=validate(tampered,nil);err==nil{t.Fatal("tampered plan accepted")}
	malicious:=fixtureSeal(t,tampered.Scopes)
	if err:=validate(malicious,nil);err==nil{t.Fatal("re-sealed unauthorized scope accepted")}
	// New native arrivals make the first approval stale. A second sealed
	// rehearsal keeps the old cutoffs and explicitly incorporates newer rows
	// in its current snapshot. Each new row must survive the reset.
	newGroup,newNews:=channelSend(group,73,when+5),channelSend(news,74,when+5)
	newOwnerBox,newMemberBox:=privateSend(81,when+5)
	if err:=validate(initial,nil);err==nil{t.Fatal("stale scope accepted after arrivals")}
	manifest:=seal()
	checkpoint:=map[int]string{}
	replay:=func(limit int)error{
		if err:=validate(manifest,checkpoint);err!=nil{return err}
		for i,x:=range manifest.Scopes{
			if _,done:=checkpoint[i];done{continue}
			if limit==0{return nil}
			switch x.Kind{
			case "kept_channel":
				r,err:=c.DeleteChannelHistory(ctx,domain.DeleteChannelHistoryRequest{
					UserID:x.Owner,ChannelID:x.Peer,ForEveryone:true,MaxID:x.Cutoff,Date:when+9,
				})
				if err!=nil||r.Offset!=0||len(r.DeletedIDs)!=1||r.DeletedIDs[0]!=x.Cutoff||r.Event.Pts==0{
					t.Fatalf("bounded channel fixture: deleted=%v offset=%d err=%v",r.DeletedIDs,r.Offset,err)
				}
			case "private_pair":
				r,err:=m.DeleteHistory(ctx,domain.DeleteHistoryRequest{
					OwnerUserID:x.Owner,Peer:domain.Peer{Type:domain.PeerTypeUser,ID:x.Peer},
					MaxDate:x.Cutoff,Revoke:true,Date:when+9,
				})
				if err!=nil||r.Offset!=0||len(r.Deleted)!=2{
					t.Fatalf("bounded two-sided fixture: deleted=%d offset=%d err=%v",len(r.Deleted),r.Offset,err)
				}
			default:return errors.New("unexpected fixture operation")
			}
			checkpoint[i]=fingerprint(x.Kind,x.Peer)
			limit--
		}
		return nil
	}
	identity:=func(peer int64) string {
		var identity string
		if err:=pool.QueryRow(ctx,fixtureChannelIdentitySQL,peer).Scan(&identity);err!=nil{t.Fatal(err)}
		return identity
	}
	stableIdentity:=map[int64]string{group:identity(group),news:identity(news)}
	beforePTS:=map[int64]int64{}
	for _,id:=range users{
		pts,err:=events.MaxContiguousPts(ctx,id)
		if err!=nil{t.Fatal(err)}
		beforePTS[id]=int64(pts)
	}
	if err:=replay(1);err!=nil||len(checkpoint)!=1{t.Fatalf("single-step fixture: %v",err)}
	// Simulate restart after confirmed native commit and durable reviewer receipt.
	// If the process crashed before that receipt, never infer its ownership of the
	// observed drift from an empty snapshot.
	if err:=validate(manifest,nil);err==nil{t.Fatal("ambiguous crash state accepted")}
	body,err:=json.Marshal(checkpoint)
	if err!=nil{t.Fatal(err)}
	checkpoint=map[int]string{}
	if err=json.Unmarshal(body,&checkpoint);err!=nil{t.Fatal(err)}
	if err=replay(3);err!=nil||len(checkpoint)!=3{t.Fatalf("resume fixture: %v",err)}
	done,err:=json.Marshal(checkpoint)
	if err!=nil{t.Fatal(err)}
	if err:=replay(3);err!=nil{t.Fatalf("idempotent replay: %v",err)}
	after,err:=json.Marshal(checkpoint)
	if err!=nil||!reflect.DeepEqual(done,after){t.Fatal("confirmed replay changed durable fixture state")}

	for peer,wantTop:=range map[int64]int{group:newGroup,news:newNews}{
		if identity(peer)!=stableIdentity[peer]{t.Fatal("retained channel identity, aliases or membership changed")}
		for _,uid:=range users{
			v,err:=c.GetChannel(ctx,uid,peer)
			if err!=nil||v.Forbidden||v.Dialog.TopMessageID!=wantTop||v.Dialog.UnreadCount>2{
				t.Fatalf("kept channel projection did not converge: top=%d unread=%d err=%v",
					v.Dialog.TopMessageID,v.Dialog.UnreadCount,err)
			}
			h,err:=c.ListChannelHistory(ctx,uid,domain.ChannelHistoryFilter{ChannelID:peer,Limit:10})
			if err!=nil||len(h.Messages)!=2||h.Messages[0].ID!=wantTop||h.Messages[1].ID!=1{
				t.Fatalf("genesis or newer channel row changed: err=%v",err)
			}
		}
	}
	for i,id:=range users{
		other:=users[1-i]
		want:=[]int{newOwnerBox,newMemberBox}[i]
		h,err:=m.ListByUser(ctx,id,domain.MessageFilter{
			HasPeer:true,Peer:domain.Peer{Type:domain.PeerTypeUser,ID:other},Limit:10,
		})
		if err!=nil||len(h.Messages)!=1||h.Messages[0].ID!=want{t.Fatalf("mailbox cutoff: err=%v",err)}
		dialogs,err:=NewDialogStore(pool).ListByUser(ctx,id,domain.DialogFilter{Limit:10})
		if err!=nil{t.Fatal(err)}
		found:=false
		for _,d:=range dialogs.Dialogs{
			if d.Peer.Type==domain.PeerTypeUser&&d.Peer.ID==other{
				found=d.TopMessage==want&&d.UnreadCount<=1
			}
		}
		pts,err:=events.MaxContiguousPts(ctx,id)
		if !found||err!=nil||int64(pts)<=beforePTS[id]{t.Fatalf("private dialog/read cursor did not converge: err=%v",err)}
	}
	t.Log("sealed exact scope, stale plan rejection, protected cutoff, uncertain checkpoint refusal and acknowledged replay passed")
}

const fixtureChannelStateSQL = `
SELECT jsonb_build_object(
  'id',c.id,'access',c.access_hash,'creator',c.creator_user_id,'type',c.broadcast,
  'deleted',c.deleted,'link',c.linked_chat_id,'monoforum',c.linked_monoforum_id,
  'pts',c.pts,'top',c.top_message_id,
  'members',(SELECT jsonb_agg(jsonb_build_array(m.user_id,m.role,m.status) ORDER BY m.user_id)
             FROM channel_members m WHERE m.channel_id=c.id),
  'aliases',(SELECT jsonb_agg(jsonb_build_array(n.username_lower,n.active,n.editable) ORDER BY n.username_lower)
             FROM peer_usernames n WHERE n.peer_type='channel' AND n.peer_id=c.id)
)::text FROM channels c WHERE c.id=$1
`

const fixtureDMStateSQL = `
SELECT jsonb_build_object(
  'visible',(SELECT jsonb_agg(jsonb_build_array(b.owner_user_id,b.box_id,b.message_date)
      ORDER BY b.owner_user_id,b.box_id)
      FROM message_boxes b WHERE NOT b.deleted AND b.peer_type='user'
      AND ((b.owner_user_id=$1 AND b.peer_id=$2) OR (b.owner_user_id=$2 AND b.peer_id=$1))),
  'pts',(SELECT jsonb_agg(jsonb_build_array(w.user_id,w.contiguous_pts) ORDER BY w.user_id)
      FROM user_update_watermarks w WHERE w.user_id IN ($1,$2))
)::text
`

const fixtureChannelIdentitySQL = `
SELECT jsonb_build_object(
  'id',c.id,'access',c.access_hash,'creator',c.creator_user_id,'type',c.broadcast,
  'deleted',c.deleted,'link',c.linked_chat_id,'monoforum',c.linked_monoforum_id,
  'members',(SELECT jsonb_agg(jsonb_build_array(m.user_id,m.role,m.status,m.admin_rights) ORDER BY m.user_id)
             FROM channel_members m WHERE m.channel_id=c.id),
  'aliases',(SELECT jsonb_agg(jsonb_build_array(n.username_lower,n.active,n.editable,n.collectible_id) ORDER BY n.username_lower)
             FROM peer_usernames n WHERE n.peer_type='channel' AND n.peer_id=c.id)
)::text FROM channels c WHERE c.id=$1
`
