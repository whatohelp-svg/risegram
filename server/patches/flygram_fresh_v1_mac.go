package webhook

// FlyGramSignedEnvelope uses the existing outbound OTP v1 signature format.
// The same MAC has the same strict input bytes, with no changes to auth.
func FlyGramSignedEnvelope(secret []byte,timestamp string,body []byte)string {
 return signature(secret,timestamp,body)
}
