-- Adapter for the public Hexagon synthetic gateway fixture at 201016c7.
-- Apply only to an isolated COPY of its app receipt database.
-- Trusted source must already have validated the grant and authenticated scope.
-- Its old Audit.begin() did not supply operationId. An app receipt ID is not
-- a destination business-write ID, so the effect field remains unknown.
CREATE VIEW a2a_receipts_v1 AS
SELECT
    scope,
    msg AS message_id,
    json_extract(data, '$.attempt.attemptId') AS attempt_id,
    '' AS operation_id,
    json_extract(data, '$.reply') AS event,
    NULL AS effect_id
FROM receipts
WHERE json_extract(data, '$.outcome') = 'applied'
  AND json_type(data, '$.attempt.attemptId') = 'text'
  AND json_extract(data, '$.attempt.scope') = scope
  AND json_extract(data, '$.attempt.messageId') = msg
  AND json_type(data, '$.reply') = 'object'
  AND (
      json_type(data, '$.reply.message') = 'object'
      OR json_extract(data, '$.reply.task.status.state') IN (
          'COMPLETED', 'FAILED', 'CANCELED', 'REJECTED',
          'TASK_STATE_COMPLETED', 'TASK_STATE_FAILED',
          'TASK_STATE_CANCELED', 'TASK_STATE_REJECTED'
      )
  );
