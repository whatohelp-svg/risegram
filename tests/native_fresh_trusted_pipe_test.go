package main
import(
 "context"
 "encoding/json"
 "io"
 "net/http"
 "net/http/httptest"
 "strings"
 "testing"

 "telesrv/internal/otpdelivery/webhook"
 "telesrv/internal/store/postgres"
)
func TestTrustedFreshAckAndControlEnvelope(t *testing.T){
 g:=strings.Repeat("e",32)
 ticket:=strings.Repeat("f",64)
 if got,ok:=privateDeliveryGrant(g,"d-1","fg1."+g+"."+ticket+".d-1");!ok||got!=ticket{t.Fatal("exact ack rejected")}
 if _,ok:=privateDeliveryGrant(g,"d-2","fg1."+g+"."+ticket+".d-1");ok{t.Fatal("wrong native delivery ack accepted")}
 if _,ok:=privateDeliveryGrant(g,"d-1","d-1");ok{t.Fatal("incumbent ack accepted as grant")}
 secret:=[]byte("synthetic-fixture-only-fresh-shared-key")
 mock:=httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter,r *http.Request){
    raw,_:=io.ReadAll(r.Body)
    var b map[string]any
    _=json.Unmarshal(raw,&b)
    t.Log("private receipt path exercised without auth key or OTP")
    if r.URL.Path!="/completion"||len(b)!=6||b["native_user_id"]!=float64(41)||
       r.Header.Get("X-Telesrv-Signature")!=webhook.FlyGramSignedEnvelope(secret,r.Header.Get("X-Telesrv-Timestamp"),raw){
       w.WriteHeader(403);return
    }
    _,_=w.Write([]byte(`{"ok":true}`))
 }))
 defer mock.Close()
 pipe:=&nativeFreshBridge{root:mock.URL,key:secret,http:mock.Client()}
 if err:=pipe.post(context.Background(),"/completion",struct{
    Version string `json:"version"`; postgres.FlyGramFreshReceipt
 }{"1",postgres.FlyGramFreshReceipt{Generation:g,Grant:ticket,Delivery:"d-1",Phone:"79869997000",User:41}});err!=nil{t.Fatal(err)}
}
