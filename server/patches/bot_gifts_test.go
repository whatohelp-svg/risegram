package botapi

import (
	"context"
	"encoding/json"
	"net/http/httptest"
	"strings"
	"testing"

	"telesrv/internal/domain"
)

type flyGateway struct {
	GatewayService
	member domain.ChannelMember
	err error
}

func (g flyGateway) BotAPIChatMember(ctx context.Context, bot int64, chat string, id int64) (domain.User, domain.ChannelMember, error) {
	if bot != 3 || chat != "@news" || id != 42 {return domain.User{},domain.ChannelMember{},domain.ErrChannelInvalid}
	return domain.User{ID:id},g.member,g.err
}

func TestFlyMemberHTTP(t *testing.T) {
	for _, tc := range []struct{
		role domain.ChannelMemberRole
		state domain.ChannelMemberStatus
		err error
		want string
		code int
	}{
		{domain.ChannelRoleAdmin,domain.ChannelMemberActive,nil,"administrator",200},
		{domain.ChannelRoleCreator,domain.ChannelMemberActive,nil,"creator",200},
		{domain.ChannelRoleMember,domain.ChannelMemberActive,nil,"member",200},
		{domain.ChannelRoleAdmin,domain.ChannelMemberLeft,nil,"left",200},
		{domain.ChannelRoleMember,domain.ChannelMemberBanned,nil,"kicked",200},
		{"","",domain.ErrChannelPrivate,"",403},
	} {
		h := &handler{gateway:flyGateway{member:domain.ChannelMember{Role:tc.role,Status:tc.state},err:tc.err}}
		w := httptest.NewRecorder()
		req := httptest.NewRequest("POST","/getChatMember", strings.NewReader(`{"chat_id":"@news","user_id":42}`))
		req.Header.Set("Content-Type","application/json")
		h.flyGetChatMember(w,req,3)
		var out struct{OK bool; Result struct{Status string; User struct{ID int64}}}
		if err := json.Unmarshal(w.Body.Bytes(),&out);err != nil || w.Code != tc.code || out.Result.Status != tc.want || (tc.code == 200 && (!out.OK || out.Result.User.ID!=42)){
			t.Fatalf("member response %d %s",w.Code,w.Body.String())
		}
	}
}

func TestFlyGiftProjection(t *testing.T) {
	sender := domain.Peer{Type:domain.PeerTypeUser,ID:42}
	a := &domain.MessageServiceAction{Kind:domain.MessageServiceActionStarGiftUnique,
		StarGiftUnique:&domain.MessageStarGiftUniqueAction{FromUserID:42, Transferred:true,
			Gift:domain.UniqueStarGift{ID:9007199254740993, GiftID:7, Slug:"Pepe-10", Num:10,Owner:domain.Peer{Type:domain.PeerTypeUser,ID:3}}}}
	msg := domain.Message{OwnerUserID:3,ID:25,Peer:sender,From:sender,Media:&domain.MessageMedia{Kind:domain.MessageMediaKindService,ServiceAction:a}}
	out := apiMessage(msg,nil)
	u := out["unique_gift"].(map[string]any)
	if !apiMessageProjectable(msg) || u["owned_gift_id"]!="25" || u["gift"].(map[string]any)["id"]!="9007199254740993" || out["from"].(map[string]any)["id"]!=int64(42){t.Fatal(out)}
	msg.Forward=&domain.MessageForward{}
    if apiMessageProjectable(msg){t.Fatal("forwarded gift")}
    msg.Forward=nil
    msg.OwnerUserID=4
	if apiMessageProjectable(msg){t.Fatal("wrong recipient")}
	msg.OwnerUserID=3
	a.StarGiftUnique.Refunded=true
	if apiMessageProjectable(msg){t.Fatal("retired transfer")}
	a.Kind=domain.MessageServiceActionStarGift
	a.StarGift=&domain.MessageStarGiftAction{FromUserID:42,GiftID:5,PeerUserID:3,Stars:50,PrepaidUpgradeHash:"sensitive"}
	encoded,_:=json.Marshal(apiMessage(msg,nil))
	if !apiMessageProjectable(msg) || !strings.Contains(string(encoded),`"star_count":50`) || strings.Contains(string(encoded),"sensitive"){t.Fatal(string(encoded))}
	msg.Out=true
	if apiMessageProjectable(msg) || apiMessage(msg,nil)["gift"]!=nil {t.Fatal("sender copy")}
}

type flyInvoiceIssuer struct { InvoiceService }
func (flyInvoiceIssuer) FlyCreateInvoiceLink(ctx context.Context,botID int64,title,description,payload string,amount int64)(string,error){
    if botID!=3 || (amount!=50000 && amount!=1_000_000_000) || title!="MRKT" || payload!="order1" {return "",domain.ErrBotInvoiceInvalid}
    return "https://t.me/$test",nil
}
func TestFlyInvoiceLinkHTTP(t *testing.T){
    h:=&handler{invoices:flyInvoiceIssuer{}}
    for _,test:=range []struct{amount string; code int}{
        {"50000",200},{"1000000000",200},{"1000000001",400},{"0",400},{"-1",400},{"1.2",400},
    }{
        req:=httptest.NewRequest("POST","/createInvoiceLink",strings.NewReader(`{"currency":"XTR","title":"MRKT","description":"Top up","payload":"order1","prices":[{"label":"Stars","amount":`+test.amount+`}]}`))
        req.Header.Set("Content-Type","application/json")
        w:=httptest.NewRecorder()
        h.flyInvoiceLink(w,req,3)
        if w.Code!=test.code || (w.Code==200 && !strings.Contains(w.Body.String(),"https://t.me/$test")) {t.Fatalf("%s: %d %s",test.amount,w.Code,w.Body)}
    }
}

func TestFlyInvoicePriceBounds(t *testing.T) {
	for _, tt := range []struct {
		raw string
		want int64
	}{
		{"1", 1}, {"999999999", 999999999}, {"1000000000", 1000000000},
		{"1000000001", 0}, {"2500000000", 0}, {"9223372036854775808", 0},
		{"0", 0}, {"-1", 0}, {"1.5", 0},
	} {
		for _, pair := range [][2]string{{tt.raw, ""}, {"", `[{"label":"Stars","amount":`+tt.raw+`}]`}} {
			got, err := invoiceAmount(pair[0], pair[1])
			if got != tt.want || (err != nil) != (tt.want == 0) {
				t.Fatalf("price %v: got %d, %v", pair, got, err)
			}
		}
	}
}
