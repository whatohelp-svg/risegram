"""Derive same client/startup from exact pinned upstream executable test."""
from pathlib import Path
import sys

src=Path(sys.argv[1])
p=src/"cmd/telesrv/exe_integration_test.go"
text=p.read_text()
def replace(text, old, new):
    if text.count(old)!=1:
        raise ValueError(f"pinned fixture anchor changed: {old[:60]}")
    return text.replace(old,new)
preamble=text[:text.index("type noSecretObfuscatedResolver")]
for unused in ("tdcrypto \"github.com/iamxvbaba/td/crypto\"",
               "\"github.com/iamxvbaba/td/mtproxy\"",
               "\"github.com/iamxvbaba/td/mtproxy/obfuscator\"",
               "\"github.com/iamxvbaba/td/proto/codec\"",
               "\"github.com/iamxvbaba/td/transport\""):
    preamble=replace(preamble,"\t"+unused+"\n","")
preamble=replace(preamble, "func TestExecutablePrivateMessageRoundTrip", "func TestFreshRealmExecutableSignup")
preamble=replace(preamble,"45*time.Second","90*time.Second")
preamble=replace(preamble,"case <-time.After(4 * time.Second):","case <-time.After(15 * time.Second):")
preamble=replace(preamble,'\t"net"','\t"net"\n\t"net/http"\n\t"io"\n\t"strings"')
preamble=replace(preamble,'"TELESRV_ADVERTISE_IP=127.0.0.1",','''"TELESRV_ADVERTISE_IP=127.0.0.1",
        "TELESRV_RSA_KEY="+filepath.Join(t.TempDir(),"server.pem"),
        "TELESRV_PHONE_CODE_DELIVERY_PROVIDER=webhook",
        "TELESRV_OTP_WEBHOOK_URL="+os.Getenv("FLYGRAM_QA_LOCAL_ORIGIN")+"/qa/fresh-owner/native-delivery",
        "TELESRV_OTP_WEBHOOK_SECRET=synthetic fixture fresh key, no credentials",
    ''')
preamble=replace(preamble,'filepath.Join(repoRoot, "data", "server_rsa.pem")','strings.TrimPrefix(cmd.Env[len(cmd.Env)-4],"TELESRV_RSA_KEY=")')
preamble=preamble[:preamble.index("\tsendAndAssertHistory :=")]
a=preamble.index("\tmessagesOf :=")
b=preamble.index("\tsignUp :=",a)
preamble=preamble[:a]+preamble[b:]
preamble=replace(preamble,'hash := sent.(*tg.AuthSentCode).PhoneCodeHash','''codeHash := sent.(*tg.AuthSentCode).PhoneCodeHash
            httpReq,err:=http.NewRequestWithContext(ctx,http.MethodPost,os.Getenv("FLYGRAM_QA_LOCAL_ORIGIN")+"/fixture-complete-consent",nil)
            if err!=nil{return err}
            response,err:=http.DefaultClient.Do(httpReq)
            if err!=nil{return err}
            defer response.Body.Close()
            rawCode,err:=io.ReadAll(io.LimitReader(response.Body,32))
            if err!=nil || response.StatusCode!=200 || len(rawCode)<4 || len(rawCode)>16 {
              return fmt.Errorf("synthetic consent/delivery failed: http %d",response.StatusCode)
            }
            for _, digit := range rawCode {if digit<'0' || digit>'9'{return fmt.Errorf("unexpected synthetic delivery")}}
        ''')
preamble=preamble.replace("PhoneCodeHash: hash","PhoneCodeHash: codeHash")
preamble=replace(preamble,'PhoneCode:     "12345",','PhoneCode:     string(rawCode),')
preamble=replace(preamble,'out = *(authz.User.(*tg.User))\n\t\t\t\treturn nil','_ = authz\n                return fmt.Errorf("fixture owner already exists; expected pristine signup")')
preamble+='''\tuser:=signUp(&session.StorageMemory{}, "+88870000123", "SyntheticFreshOwner")
    if user.ID <= 0 || user.FirstName!="SyntheticFreshOwner" || user.Phone!="88870000123" {
      t.Fatal("fresh signup did not return expected native account")
    }
}
'''
(src/"cmd/telesrv/flygram_fresh_signup_qa_test.go").write_text(preamble)
