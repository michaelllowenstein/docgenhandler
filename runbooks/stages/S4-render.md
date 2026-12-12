# S4 Render

**Exit evidence:** an output from 23.4 DEV for each workflow the template uses, with template version, record or fixture ID, timestamp with timezone, and request or job ID recorded.

## Interactive (xResponse)

1. Choose the template version and a masked or synthetic record.
2. Generate a preview or a non-delivery output.
3. Save it to `corpus/candidate/<template>/` and record template ID and version, record ID, timestamp and timezone, request ID in the matrix row (`--job`).

## Batch (xDashboard or the scheduler)

1. Confirm with the job owner: job definition, unique fixture filename, input path, archive path, output path, and that delivery is suppressed in DEV.
2. Place one approved input at the agreed time (or have the owner do it). Watched folders pick files up on their own: do not drop a second copy to "nudge" it.
3. Track to a terminal state and reconcile with [05 Batch intake](../daily/05-batch-intake-and-logs.md).
4. Copy the output to `corpus/candidate/<template>/` and record the job ID.

## Analogue rendering (when DEV is unavailable)

`dgh engine compose` and `dgh compose` (the CCM lab) produce analogue outputs from XSLT or plain-text templates so the comparison and evidence steps can be rehearsed. They never replace a DEV render as evidence for a client case.

## Done when

Each workflow in the matrix has an output on file and a job or request ID, or is BLOCKED with the reason.
