"""Prepare the two read-path changes against the exact pinned gramsrv source.

Standalone draft helper only: do not wire this into the Railway/Docker build.
Run after reviewing 01_prepare.sql, and before any offline compaction fixture.
"""
from pathlib import Path
import sys


def once(source, before, after):
    if source.count(before) != 1:
        raise ValueError(f"unexpected pinned source at {before!r}")
    return source.replace(before, after, 1)


def patch(root):
    target = root / "internal/store/postgres/star_gift_collectibles.go"
    source = target.read_text(encoding="utf-8")
    source = once(
        source,
        'animationJSONExpression := "\'\'::text"\n\tif options.includeAnimationJSON {\n\t\tanimationJSONExpression = "a.animation_json::text"\n\t}',
        'animationJSONExpression := "\'\'::text"\n\tif options.includeAnimationJSON {\n\t\tanimationJSONExpression = collectibleAnimationJSONExpression(kind)\n\t}',
    )
    source = once(
        source,
        '\t\tfrom = fmt.Sprintf("picked p JOIN %s a ON a.id=p.id JOIN documents d ON d.id=a.document_id", table)\n'
        '\t\targs = append(args, options.samplePerKind)\n\t}\n\trows, err := db.Query(ctx, fmt.Sprintf(`',
        '\t\tfrom = fmt.Sprintf("picked p JOIN %s a ON a.id=p.id JOIN documents d ON d.id=a.document_id", table)\n'
        '\t\targs = append(args, options.samplePerKind)\n\t}\n'
        '\tif options.includeAnimationJSON && kind == domain.StarGiftCollectibleModel {\n'
        '\t\tfrom += flygramCollectibleModelPayloadJoin\n'
        '\t}\n\trows, err := db.Query(ctx, fmt.Sprintf(`',
    )
    source = once(
        source,
        'func (s *StarGiftStore) CollectibleAnimationJSON(ctx context.Context,',
        '// Only callers retrieving model JSON need the payload join. Documents and TGS remain unchanged.\n'
        'const flygramCollectibleModelPayloadJoin = " LEFT JOIN public.flygram_model_animation_payloads AS payload ON payload.id=a.flygram_animation_id"\n\n'
        'func collectibleAnimationJSONExpression(kind domain.StarGiftCollectibleAttributeKind) string {\n'
        '\tif kind == domain.StarGiftCollectibleModel {\n'
        '\t\treturn "COALESCE(a.animation_json, payload.animation_json)::text"\n'
        '\t}\n'
        '\treturn "a.animation_json::text"\n}\n\n'
        'func (s *StarGiftStore) CollectibleAnimationJSON(ctx context.Context,',
    )
    source = once(
        source,
        '\tvar raw []byte\n\terr := s.db.QueryRow(ctx, fmt.Sprintf(`\nSELECT a.animation_json::text FROM %s a\n'
        'JOIN star_gift_catalog c ON c.collectible_revision_id=a.collectible_revision_id\n'
        'WHERE c.gift_id=$1 AND a.id=$2`, table), giftID, attributeID).Scan(&raw)',
        '\tpayloadJoin := ""\n'
        '\tif kind == domain.StarGiftCollectibleModel {\n'
        '\t\tpayloadJoin = flygramCollectibleModelPayloadJoin\n'
        '\t}\n'
        '\tvar raw []byte\n\terr := s.db.QueryRow(ctx, fmt.Sprintf(`\nSELECT %s FROM %s a%s\n'
        'JOIN star_gift_catalog c ON c.collectible_revision_id=a.collectible_revision_id\n'
        'WHERE c.gift_id=$1 AND a.id=$2`, collectibleAnimationJSONExpression(kind), table, payloadJoin), giftID, attributeID).Scan(&raw)',
    )
    target.write_text(source, encoding="utf-8")


if __name__ == "__main__":
    patch(Path(sys.argv[1]))
