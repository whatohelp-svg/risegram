package postgres

import (
	"encoding/json"
	"sync"
	"time"

	"telesrv/internal/domain"
)

// Keep only immutable public attribute pools per store. Encoded entries bound
// retained memory and give each caller independent document and animation data.
type flyPreviewCache struct {
	mu      sync.Mutex
	entries map[int64]flyPreviewEntry
	size    int
}
type flyPreviewEntry struct {
	data    []byte
	expires time.Time
}
type flyPool struct {
	Models, Patterns, Backdrops []domain.StarGiftCollectibleAttribute
}

const flyPoolBudget = 16 << 20

func (c *flyPreviewCache) load(r *domain.StarGiftCollectibleRevision) bool {
	c.mu.Lock()
	entry, ok := c.entries[r.ID]
	c.mu.Unlock()
	if !ok || !time.Now().Before(entry.expires) {
		return false
	}
	var p flyPool
	if json.Unmarshal(entry.data, &p) != nil {
		return false
	}
	r.Models, r.Patterns, r.Backdrops = p.Models, p.Patterns, p.Backdrops
	return true
}

func (c *flyPreviewCache) save(r domain.StarGiftCollectibleRevision) {
	data, err := json.Marshal(flyPool{r.Models, r.Patterns, r.Backdrops})
	if err != nil || len(data) > flyPoolBudget {
		return
	}
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.entries == nil {
		c.entries = make(map[int64]flyPreviewEntry)
	}
	c.size -= len(c.entries[r.ID].data)
	delete(c.entries, r.ID)
	for c.size+len(data) > flyPoolBudget || len(c.entries) >= 128 {
		var oldest int64
		var expiry time.Time
		for id, e := range c.entries {
			if expiry.IsZero() || e.expires.Before(expiry) {
				oldest, expiry = id, e.expires
			}
		}
		c.size -= len(c.entries[oldest].data)
		delete(c.entries, oldest)
	}
	c.entries[r.ID] = flyPreviewEntry{data, time.Now().Add(15 * time.Minute)}
	c.size += len(data)
}
