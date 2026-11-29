-- Issue #242: evidence inventory only. Run in a consistent READ ONLY transaction.
-- Never use absence of rows as permission to delete a file. Exact URL text is not
-- an object identity; aliases, external hosts, backups and concurrent writers need
-- separate review. Do not remove deleted/unpublished/unsupported records here.
WITH RECURSIVE snapshot_nodes(record_id, path, value) AS (
    SELECT record_id, ARRAY[]::text[], content_snapshot FROM activity_record_contents
    UNION ALL
    SELECT n.record_id, n.path || child.key, child.value
    FROM snapshot_nodes n
    CROSS JOIN LATERAL (
        SELECT key, value FROM jsonb_each(
            CASE WHEN jsonb_typeof(n.value)='object' THEN n.value ELSE '{}'::jsonb END)
        UNION ALL
        SELECT (ordinality-1)::text, value FROM jsonb_array_elements(
            CASE WHEN jsonb_typeof(n.value)='array' THEN n.value ELSE '[]'::jsonb END)
            WITH ORDINALITY
    ) child
), scalar_images(source_table, source_id, field_path, image_url) AS (
    SELECT 'hobbies', hobby_id::text, 'thumbnail_url', thumbnail_url FROM hobbies
    UNION ALL SELECT 'activities', activity_id::text, 'thumbnail_url', thumbnail_url FROM activities
    UNION ALL SELECT 'activity_steps', activity_step_id::text, 'image_url', image_url FROM activity_steps
    UNION ALL SELECT 'activity_record_steps', record_id::text || ':' || step_id::text,
        'image_url', image_url FROM activity_record_steps
), evidence AS (
    SELECT source_table, source_id, field_path, image_url,
        CASE WHEN btrim(image_url)='' THEN 'blank_image_reference' END AS blocker
    FROM scalar_images WHERE image_url IS NOT NULL
    UNION ALL
    SELECT 'activity_record_contents', record_id::text, array_to_string(path, '.'),
        CASE WHEN jsonb_typeof(value)='string' THEN value #>> '{}' END,
        CASE
            WHEN jsonb_typeof(value) NOT IN ('string','null') THEN 'non_string_image_reference'
            WHEN jsonb_typeof(value)='string' AND btrim(value #>> '{}')='' THEN 'blank_image_reference'
            WHEN path<>ARRAY['thumbnailUrl'] AND NOT (
                cardinality(path)=3 AND path[1]='steps' AND path[2] ~ '^[0-9]+$'
                AND path[3]='imageUrl') THEN 'unrecognized_image_path'
        END
    FROM snapshot_nodes
    WHERE path[cardinality(path)] IN ('thumbnailUrl','imageUrl')
      AND (value<>'null'::jsonb OR (path<>ARRAY['thumbnailUrl'] AND NOT (
            cardinality(path)=3 AND path[1]='steps' AND path[2] ~ '^[0-9]+$' AND path[3]='imageUrl')))
    UNION ALL
    SELECT 'activity_record_contents', record_id::text, '$', NULL,
        'unknown_snapshot_schema_or_shape'
    FROM activity_record_contents
    WHERE snapshot_schema_version<>1
       OR jsonb_typeof(content_snapshot)<>'object'
       OR NOT content_snapshot ? 'thumbnailUrl'
       OR EXISTS (SELECT 1 FROM jsonb_object_keys(
           CASE WHEN jsonb_typeof(content_snapshot)='object' THEN content_snapshot ELSE '{}'::jsonb END) AS k(key)
           WHERE key NOT IN ('activityId','title','thumbnailUrl','durationMinutes','estimatedCost',
             'difficulty','indoorOutdoor','isSaved','hobbyId','stageId','stageNumber','description',
             'contentVersion','materials','steps','cautions','contentUpdatedAt'))
       OR (content_snapshot ? 'steps' AND jsonb_typeof(content_snapshot->'steps')<>'array')
    UNION ALL
    SELECT 'activity_record_contents', record_id::text, array_to_string(path, '.'), NULL,
        'unknown_embedded_step_shape'
    FROM snapshot_nodes
    WHERE cardinality(path)=2 AND path[1]='steps'
      AND (jsonb_typeof(value)<>'object' OR NOT value ? 'imageUrl')
    UNION ALL
    SELECT 'activity_record_contents', record_id::text, array_to_string(path, '.'), NULL,
        'unknown_snapshot_nested_shape'
    FROM snapshot_nodes
    WHERE (cardinality(path)=1 AND path[1] IN ('materials','steps','cautions')
            AND jsonb_typeof(value)<>'array')
       OR (cardinality(path)=2 AND path[1] IN ('materials','steps') AND (
            jsonb_typeof(value)<>'object'
            OR EXISTS (SELECT 1 FROM jsonb_object_keys(
                CASE WHEN jsonb_typeof(value)='object' THEN value ELSE '{}'::jsonb END) AS k(key)
                WHERE (path[1]='materials' AND key NOT IN
                    ('materialId','name','quantity','isRequired','acquisitionType'))
                   OR (path[1]='steps' AND key NOT IN
                    ('stepId','stepNumber','title','description','isRequired','imageUrl')))))
       OR (cardinality(path)=2 AND path[1]='cautions' AND jsonb_typeof(value)<>'string')
    UNION ALL
    SELECT 'activity_record_contents', record_id::text, array_to_string(path, '.'), NULL,
        'invalid_snapshot_scalar_type'
    FROM snapshot_nodes
    WHERE jsonb_typeof(value)<>'null' AND (
        (cardinality(path)=1 AND (
            (path[1] IN ('activityId','durationMinutes','estimatedCost','hobbyId','stageId',
                'stageNumber','contentVersion') AND jsonb_typeof(value)<>'number')
            OR (path[1] IN ('title','thumbnailUrl','difficulty','indoorOutdoor','description',
                'contentUpdatedAt') AND jsonb_typeof(value)<>'string')
            OR (path[1]='isSaved' AND jsonb_typeof(value)<>'boolean')))
        OR (cardinality(path)=3 AND path[1] IN ('materials','steps') AND (
            (path[3] IN ('materialId','stepId','stepNumber') AND jsonb_typeof(value)<>'number')
            OR (path[3] IN ('name','quantity','acquisitionType','title','description','imageUrl')
                AND jsonb_typeof(value)<>'string')
            OR (path[3]='isRequired' AND jsonb_typeof(value)<>'boolean'))))
    UNION ALL
    SELECT 'activity_records', r.activity_record_id::text, '$', NULL,
        'missing_historical_snapshot'
    FROM activity_records r
    LEFT JOIN activity_record_contents c ON c.record_id=r.activity_record_id
    WHERE c.record_id IS NULL
)
SELECT source_table, source_id, field_path, image_url, blocker
FROM evidence
ORDER BY source_table, source_id, field_path, image_url NULLS FIRST, blocker NULLS FIRST;
