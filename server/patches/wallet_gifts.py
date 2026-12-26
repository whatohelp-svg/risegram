"""Register Layer 233 wallet moves using the existing checked withdrawal gate."""
from pathlib import Path

p = Path('internal/rpc/payments.go')
s = p.read_text()
anchor = 'registerRPC[*tg.PaymentsGetStarGiftWithdrawalURLRequest]'
assert s.count(anchor) == 1
p.write_text(s.replace(anchor, '''registerRPC[*tg.PaymentsWithdrawStarGiftRequest](d, tlprofile.SemanticMethodPaymentsWithdrawStarGift, func(ctx context.Context, req *tg.PaymentsWithdrawStarGiftRequest) (any,error) {
        return r.flyWithdrawGift(ctx,req)
    })
    ''' + anchor))

p = Path('internal/rpc/payments_star_gift_lifecycle.go')
s = p.read_text()
start = s.index('// starGiftWithdrawalURL is the shared')
func = s.index('func (r *Router) starGiftWithdrawalURL(', start)
body = s.index('if r.deps.Gifts == nil', func)
end = s.index('withdrawal, err := r.deps.Gifts.Withdraw(', body)
for guard in ('checkProof(userID, authKeyID, now)', 'authorization.PasswordPending',
              'PASSWORD_TOO_FRESH_', 'SESSION_TOO_FRESH_', 'STARGIFT_OWNER_INVALID'):
    assert guard in s[body:end]
signature = s[func:body].replace('starGiftWithdrawalURL(', 'checkedGiftWithdrawal(').replace(
    '*tg.PaymentsStarGiftWithdrawalURL, error', '*domain.StarGiftWithdrawalRequest, error')
tail = 'domain.StarGiftWithdrawalRequest{UserID: userID, Ref: ref, Date: int(now.Unix())}'
assert s[end:].startswith('withdrawal, err := r.deps.Gifts.Withdraw(ctx, '+tail+')')
p.write_text(s[:start] + '// All wallet and URL withdrawals share the same proof, age and ownership checks.\n' +
    signature + s[body:end] + 'return &' + tail + ', nil\n}\n\n' + s[func:body] + '''
    checked, err := r.checkedGiftWithdrawal(ctx,input,checkProof)
    if err != nil { return nil,err }
    ''' + s[end:].replace(tail,'*checked',1))
