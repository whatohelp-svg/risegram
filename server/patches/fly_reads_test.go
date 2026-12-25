package postgres

import (
    "context"
    "testing"

    "telesrv/internal/domain"
)

func TestFlyGramReadBatch(t *testing.T) {
    ctx := context.Background()
    pool := testPool(t)
    users := NewUserStore(pool)
    suffix := randomSuffix(t)
    first := createTestUser(t, ctx, users, "+1678"+suffix+"01", "First", "")
    second := createTestUser(t, ctx, users, "+1678"+suffix+"02", "Second", "")
    t.Cleanup(func() {
        _, _ = pool.Exec(ctx, "DELETE FROM users WHERE id = ANY($1::bigint[])", []int64{first.ID, second.ID})
    })
    messages := NewMessageStore(pool)
    _, err := messages.SendPrivateText(ctx, domain.SendPrivateTextRequest{
        SenderUserID: first.ID, RecipientUserID: second.ID,
        RandomID: 181922, Message: "reaction test", Date: 1800001000,
    })
    if err != nil {
        t.Fatal(err)
    }
    if _, err = pool.Exec(ctx, "UPDATE message_boxes SET reaction_unread=true WHERE owner_user_id=$1 AND peer_id=$2",first.ID,second.ID); err != nil {
        t.Fatal(err)
    }
    for _, want := range []int{1, 0} {
        got, err := messages.ReadPeerReactions(ctx,first.ID,domain.Peer{Type:domain.PeerTypeUser,ID:second.ID})
        if err != nil || got != want {
            t.Fatalf("cleared %d want %d, err %v",got,want,err)
        }
    }
    channels := NewChannelStore(pool)
    created, err := channels.CreateChannel(ctx,domain.CreateChannelRequest{
        CreatorUserID:first.ID, Title:"Reaction "+suffix, Megagroup:true, MemberUserIDs:[]int64{second.ID}, Date:1700000900,
    })
    if err != nil {
        t.Fatal(err)
    }
    id := created.Channel.ID
    t.Cleanup(func() { _,_ = pool.Exec(ctx,"DELETE FROM channels WHERE id=$1",id) })
    sent, err := channels.SendChannelMessage(ctx,domain.SendChannelMessageRequest{
        UserID:first.ID,ChannelID:id,RandomID:12345,Message:"test",Date:1700000901,
    })
    if err != nil {
        t.Fatal(err)
    }
    _, err = channels.SetChannelMessageReactions(ctx,domain.SetChannelMessageReactionsRequest{
        UserID:second.ID,ChannelID:id,MessageID:sent.Message.ID,Date:1700000902,
        Reactions:[]domain.MessageReaction{{Type:domain.MessageReactionEmoji,Emoticon:"🔥"}},
    })
    if err != nil {
        t.Fatal(err)
    }
    read, err := channels.ReadChannelReactions(ctx, domain.ReadChannelReactionsRequest{UserID:first.ID,ChannelID:id})
    if err != nil || read.Cleared!=1 || read.Remaining!=0 || read.Offset!=0 {
        t.Fatalf("read=%+v err=%v",read,err)
    }
}
