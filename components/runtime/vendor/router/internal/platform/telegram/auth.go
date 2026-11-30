package telegram

import (
	"context"
	"crypto/subtle"
)

func (s StaticBinding) Authorize(_ context.Context, r Route) (Binding, error) {
	if s.Account == "" || s.Owner == "" || s.Conversation == "" || s.Persona == "" {
		return Binding{}, ErrUnauthorized
	}
	if !same(s.Account, r.Account) || !same(s.Owner, r.User) ||
		!same(s.Conversation, r.Conversation) || !same(s.Topic, r.Topic) {
		return Binding{}, ErrUnauthorized
	}
	return Binding{Persona: s.Persona, Owner: s.Owner}, nil
}

func same(a, b string) bool {
	if len(a) != len(b) {
		return false
	}
	return subtle.ConstantTimeCompare([]byte(a), []byte(b)) == 1
}
