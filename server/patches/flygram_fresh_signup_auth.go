package auth

import (
 "context"
 "telesrv/internal/domain"
)

// FlyGramFreshSignupCommitter operates only inside the explicitly sealed fresh
// range and after the existing one-time verified SMS marker was consumed.
type FlyGramFreshSignupCommitter interface {
 HandlesPhone(string) bool
 CommitVerifiedSignup(context.Context, domain.Authorization, domain.User, string) (domain.User,error)
}

func WithFlyGramFreshSignupCommitter(c FlyGramFreshSignupCommitter) Option {
 return func(s *Service){ s.flygramFreshSignup=c }
}
