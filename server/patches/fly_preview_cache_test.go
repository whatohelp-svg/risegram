package postgres

import (
	"testing"
	"time"

	"telesrv/internal/domain"
)

func TestFlyPreviewCache(t *testing.T) {
	var c flyPreviewCache
	r := domain.StarGiftCollectibleRevision{ID: 42, Issued: 1, Models: []domain.StarGiftCollectibleAttribute{{Document: &domain.Document{FileReference: []byte{1}}}}}
	c.save(r)
	r.Models[0].Document.FileReference[0] = 2
	r.Issued = 3
	if !c.load(&r) || r.Issued != 3 || r.Models[0].Document.FileReference[0] != 1 {
		t.Fatal("shared data or stale metadata")
	}
	if c.load(&domain.StarGiftCollectibleRevision{ID: 43}) {
		t.Fatal("cross-revision hit")
	}
	e := c.entries[r.ID]
	e.expires = time.Now().Add(-time.Second)
	c.entries[r.ID] = e
	if c.load(&r) {
		t.Fatal("expired hit")
	}
	for i := range 150 {
		r.ID = int64(i)
		c.save(r)
	}
	if len(c.entries) > 128 || c.size > flyPoolBudget {
		t.Fatal("cache limit")
	}
}
