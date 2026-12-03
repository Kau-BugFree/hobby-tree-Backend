-- Existing content never populated quantity_description; every quantity/condition
-- note was instead typed straight into material_name as a trailing "(...)" (e.g.
-- "준비된 멸치·다시마 육수 800ml(직접 만들면 별도 시간 필요)"). Production data was
-- checked first: every affected name has exactly one well-formed trailing
-- parenthetical (no unmatched or non-trailing parens, no row where the stripped
-- name would be empty), so this split is safe and deterministic. This matters
-- beyond display - the nightly item-recommendation catalog refresh searches the
-- external provider using material_name verbatim, and a parenthetical packed with
-- unrelated words (conditions, alternatives, "선택") was starving that search of
-- real matches.
UPDATE activity_materials
SET
    quantity_description = btrim(substring(material_name from '\(([^()]*)\)$')),
    material_name = btrim(regexp_replace(material_name, '\s*\([^()]*\)$', ''))
WHERE material_name ~ '\([^()]*\)$'
  AND (quantity_description IS NULL OR btrim(quantity_description) = '')
  AND btrim(regexp_replace(material_name, '\s*\([^()]*\)$', '')) <> '';
