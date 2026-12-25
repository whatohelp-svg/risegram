"""Batch only write-only inserts in the existing collectible transaction."""
from pathlib import Path

p = Path('internal/store/postgres/star_gift_collectibles.go')
s = p.read_text()
a = s.index('media := NewMediaStore(tx)', s.index('func (s *StarGiftStore) PublishCollectibleRevision'))
b = s.index('if _, err := tx.Exec(ctx, `\nUPDATE star_gift_collectible_revisions', a)
body = s[a:b]
assert body.count('tx.Exec(ctx,') == 3
assert body.count('if _, err := tx.Exec(ctx,') == 3
body = body.replace('media := NewMediaStore(tx)', '''writes := &poolInserts{Tx: tx}
        media := NewMediaStore(writes)''').replace('tx.Exec(ctx,', 'writes.Exec(ctx,')
body += '''if err := writes.flush(ctx); err != nil {
        return fmt.Errorf("flush collectible attributes: %w", err)
    }
    '''
p.write_text(s[:a]+body+s[b:])
