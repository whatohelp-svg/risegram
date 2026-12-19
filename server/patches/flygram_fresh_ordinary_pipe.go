package main
import(
 "bytes"
 "context"
 "encoding/json"
 "errors"
 "fmt"
 "io"
 "net/http"
 "net/url"
 "strings"
 "sync"
 "time"
 "regexp"

 "github.com/jackc/pgx/v5/pgxpool"
 "telesrv/internal/otpdelivery"
 "telesrv/internal/otpdelivery/webhook"
 "telesrv/internal/rpc"
 "telesrv/internal/store/postgres"
)

const freshRoot="/internal/flygram-fresh-ordinary/v1"
var receiptGrant=regexp.MustCompile(`^[a-f0-9]{64}$`)

type nativeFreshBridge struct{
 store *postgres.FlyGramFreshSignup
 authKeys *postgres.AuthKeyStore
 ordinary,fresh otpdelivery.Sender
 root string
 key []byte
 http *http.Client
 once sync.Once
}

func newNativeFreshBridge(pool *pgxpool.Pool,s *postgres.FlyGramFreshSignup,ordinary otpdelivery.Sender,
 raw,key string)(*nativeFreshBridge,error){
 if s==nil{return nil,nil}
 endpoint,err:=url.Parse(raw)
 if err!=nil||endpoint.Scheme!="https"||endpoint.Hostname()==""||endpoint.User!=nil||
    endpoint.RawQuery!=""||endpoint.Fragment!=""||endpoint.Path!=freshRoot+"/native-delivery"||
    len(key)<32||ordinary==nil{return nil,errors.New("invalid dedicated fresh signup transport")}
 client:=&http.Client{Timeout:8*time.Second,CheckRedirect:func(_ *http.Request,_ []*http.Request)error{return http.ErrUseLastResponse}}
 sender,err:=webhook.New(webhook.Config{URL:raw,Secret:key,Client:client})
 if err!=nil{return nil,err}
 return &nativeFreshBridge{
   store:s,authKeys:postgres.NewAuthKeyStore(pool),ordinary:ordinary,fresh:sender,
   root:strings.TrimSuffix(raw,"/native-delivery"),key:[]byte(key),http:client,
 },nil
}
func(b *nativeFreshBridge) Deliver(ctx context.Context,r otpdelivery.Request)(otpdelivery.Result,error){
 if !b.store.HandlesPhone(r.Recipient){return b.ordinary.Deliver(ctx,r)}
 if r.Purpose!=otpdelivery.PurposeLoginSMS||r.Channel!=otpdelivery.ChannelSMS{
   return otpdelivery.Result{},errors.New("fresh signup delivery purpose not allowed")
 }
 key,ok:=rpc.AuthKeyIDFrom(ctx)
 if !ok{return otpdelivery.Result{},errors.New("missing native signup identity")}
 k,found,err:=b.authKeys.Get(ctx,key)
 if err!=nil||!found||k.ExpiresAt!=0{return otpdelivery.Result{},errors.New("permanent native signup identity not proved")}
 if err=b.store.RequireLiveRealm(ctx);err!=nil{return otpdelivery.Result{},err}
 result,err:=b.fresh.Deliver(ctx,r)
 if err!=nil{return otpdelivery.Result{},err}
 grant,ok:=privateDeliveryGrant(b.store.Generation(),r.DeliveryID,result.ProviderMessageID)
 if !ok{return otpdelivery.Result{},errors.New("exact fresh private delivery not acknowledged")}
 if err=b.store.RecordAcknowledgedDelivery(ctx,r,grant,key);err!=nil{
    // Inbound provider may already have delivered the code. Do not enable it
    // without native receipt persistence and never route it to the old sender.
    return otpdelivery.Result{},errors.New("fresh signup receipt not persisted")
 }
 return result,nil
}
func privateDeliveryGrant(g,delivery,ack string)(string,bool){
 p:=strings.Split(ack,".")
 if len(p)!=4||p[0]!="fg1"||p[1]!=g||p[3]!=delivery||!receiptGrant.MatchString(p[2]){
   return "",false
 }
 return p[2],true
}

// Same private request MAC as the pinned OTP webhook. Never serialize an auth
// key, token or code here. The ack endpoint accepts only commit outbox fields.
func(b *nativeFreshBridge) post(ctx context.Context,path string,body any)error{
 raw,err:=json.Marshal(body)
 if err!=nil{return err}
 request,err:=http.NewRequestWithContext(ctx,http.MethodPost,b.root+path,bytes.NewReader(raw))
 if err!=nil{return err}
 stamp:=fmt.Sprint(time.Now().Unix())
 request.Header.Set("Content-Type","application/json")
 request.Header.Set("X-Telesrv-Timestamp",stamp)
 request.Header.Set("X-Telesrv-Signature",webhook.FlyGramSignedEnvelope(b.key,stamp,raw))
 answer,err:=b.http.Do(request)
 if err!=nil{return err}
 defer answer.Body.Close()
 var ack struct{OK bool `json:"ok"`}
 data,err:=io.ReadAll(io.LimitReader(answer.Body,4097))
 if err!=nil||len(data)>4096||answer.StatusCode!=200||
    json.Unmarshal(data,&ack)!=nil||!ack.OK{return errors.New("fresh bridge acknowledgement invalid")}
 return nil
}

func(b *nativeFreshBridge) ListenReady(ctx context.Context) {
 if b==nil{return}
 b.once.Do(func(){go b.work(ctx)})
}
func(b *nativeFreshBridge) work(ctx context.Context){
 t:=time.NewTicker(10*time.Second);defer t.Stop()
 for {
    if b.store.RequireLiveRealm(ctx)==nil && b.post(ctx,"/readiness",map[string]string{
       "version":"1","generation":b.store.Generation(),
    })==nil{
       if rows,err:=b.store.PendingReceipts(ctx);err==nil{
          for _,r:=range rows{
             if b.post(ctx,"/completion",struct{ Version string `json:"version"`; postgres.FlyGramFreshReceipt }{"1",r})!=nil{
                break
             }
             if b.store.AckReceipt(ctx,r)!=nil{break}
          }
       }
    }
    select{case <-ctx.Done():return;case <-t.C:}
 }
}
