package rpc

import (
	"context"
	"errors"
	"testing"

	"telesrv/internal/domain"
)

type flyChannels struct {
	ChannelsService
	admin bool
}

func (c flyChannels) ResolvePublicUsername(ctx context.Context, bot int64, name string)(domain.Channel,bool,error) {
	return domain.Channel{ID:12},name=="news",nil
}

func (c flyChannels) GetParticipant(ctx context.Context, viewer,cid,uid int64)(domain.ChannelMember,error) {
	if cid!=12 || viewer!=3 {return domain.ChannelMember{},domain.ErrChannelInvalid}
	if uid!=viewer {return domain.ChannelMember{},domain.ErrUserNotParticipant}
	m:=domain.ChannelMember{Role:domain.ChannelRoleMember,Status:domain.ChannelMemberActive}
	if c.admin {m.Role=domain.ChannelRoleAdmin}
	return m,nil
}

type flyUsers struct{UsersService}
func (flyUsers) ByID(ctx context.Context, viewer, id int64)(domain.User,bool,error) {
	return domain.User{ID:id},true,nil
}

func TestFlyMemberPermissions(t *testing.T) {
	r:=&Router{}
	r.deps.Users=flyUsers{}
	for _, chat:=range []string{"@news","-1000000000012"}{
		r.deps.Channels=flyChannels{admin:true}
		u,m,err:=r.BotAPIChatMember(context.Background(),3,chat,7)
		if err!=nil || m.Status!=domain.ChannelMemberLeft || u.ID!=7 {t.Fatal(u,m,err)}
		r.deps.Channels=flyChannels{}
		_,_,err=r.BotAPIChatMember(context.Background(),3,chat,7)
		if !errors.Is(err,domain.ErrChannelPrivate){t.Fatal(err)}
	}
}
