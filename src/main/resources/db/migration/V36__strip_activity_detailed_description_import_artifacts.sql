-- Every PUBLISHED activity's detailed_description still carries three leftover
-- markers from the original content import (checked against production data
-- first - all 386 published rows match exactly, no exceptions):
--   - a literal "[임시 데이터 · html-demo-...]" header on the first line
--   - a "원본 단계: X / 앱 저장 단계: Y" bookkeeping line partway through
--   - a "출처: <file>.html / <key>" source line on the last line
-- These are shown verbatim to real users on the activity detail page. The
-- "(원문 추정)" aside inside the duration line is left alone - unlike the
-- three above, it sits next to a real value (the estimated duration) rather
-- than replacing one.
UPDATE activities
SET detailed_description = btrim(
    regexp_replace(
        regexp_replace(
            regexp_replace(detailed_description, '^\[임시 데이터[^\n\]]*\]\s*\n+', ''),
            '\n+원본 단계: *[0-9]+ */ *앱 저장 단계: *[0-9]+\n+', E'\n\n'
        ),
        '\n+출처:[^\n]*\s*$', ''
    )
)
WHERE review_status = 'PUBLISHED'
  AND detailed_description LIKE '[임시 데이터%';
