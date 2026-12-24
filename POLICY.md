# Routing, capacity and budgets

The tracker proposes model IDs from the host-verified inventory. A host role order defines which IDs or families are eligible. Per-role orders override `gate` or `bulk`. A family must match an entire model-ID component separated by `-`, `:`, `/`, spaces, `.`, or `_`. Exact IDs also work. The inventory order resolves ties. Use `refresh` to replace inventory and unavailable IDs after a host change. Blocking a confirmed worker with `--quota` marks its ID unavailable for later attempts.

Planning, testing and review keep their configured gate preferences in every mode. The policy checks affordable alternatives within the eligible role. When no eligible delegate fits, `fallback: solo` lets the coordinator take an affordable attempt. `fallback: stop` leaves the work waiting.

| Mode | Bulk model preference | Delegate slots |
|---|---|---|
| `balanced` | Role order. A task marked `complexity: high` promotes models also listed in `gate`. | All verified slots within `max_workers` |
| `economy` | Lowest known estimated cost first, then configured economy order. Without a price, the order and preference for bulk models act as heuristics. | One by default |
| `quality` | Gate-capable models in gate order, then the ordinary role order. | All verified slots within `max_workers` |
| `speed` | Configured speed order and then the ordinary role order. | All verified slots within `max_workers` |

The shipped efficiency orders express routing preferences. Configure your own orders for hosts with different models or observed performance. An optional `policy` object in the route configuration supports these settings.

| Setting | Meaning |
|---|---|
| `economy_order`, `speed_order` | Ordered model IDs or families. Use a list for every bulk role or an object with role-specific lists and optional `bulk` defaults. |
| `economy_max_workers` | Positive worker cap for economy. Use `null` to allow the full allocation in economy. |
| `overhead_tokens` | Nonnegative token estimate added to each delegated attempt with an `estimate_tokens` value. Defaults to zero. |
| `cost_per_million_tokens` | Map of exact model IDs to estimated blended cost in microUSD per million tokens. Include `@current` if you have a usable session rate. |

Economy can prefer an idle coordinator for an explicitly low-complexity bulk task when its token estimate is at most the configured delegate overhead. The attempt must fit the budget and the cost estimate must be at most the lowest known delegate estimate whenever delegate prices are known. The coordinator has one separate lane. Lost workers hold their lanes and reservations until their state is reconciled or their attempts are confirmed stopped. A change in mode applies to subsequent assignments.

## Accounting

`estimate_tokens` and `estimate_cost` on a task apply to each attempt. Cost values use integer microUSD. One US dollar is 1,000,000 microUSD. When a task has a token estimate and its selected model has a configured rate, the tracker can derive an estimated cost by rounding up to the next microUSD. An explicit task cost estimate takes precedence. Include all anticipated costs in a task-level estimate when using it with delegated overhead.

Set an admission budget with `init --token-limit N --cost-limit N`. Limits are independent. A limited dimension needs an estimate for every admitted attempt. The tracker holds those estimates at `start`. Report measured usage with `done` or `block` using `--tokens N` and `--cost N`. Each reported value replaces the hold in its dimension. Unreported usage retains the corresponding estimate where available. A retry or reopened task starts a fresh hold and earlier usage remains charged to the run. Estimates constrain new assignments. An attempt can consume more than it reserved, and reported overruns appear in the balance.

The `cost` result and status budget fields report each dimension separately.

| Field | Meaning |
|---|---|
| `limit` | Configured maximum, or `null` for unlimited |
| `actual` | Sum of reported usage from settled attempts |
| `estimated` | Sum of estimates retained for settled attempts with unreported usage |
| `reserved` | Sum of estimates held by current attempts |
| `unreported` | Count of settled attempts with missing actual usage |
| `unknown` | Count of current or settled attempts with neither an available estimate nor reported usage |
| `remaining` | Limit minus actual, estimated and reserved usage. `null` when unlimited or there is unknown usage. A negative balance means the limit was exceeded. |

A finite limit with unknown prior usage pauses new admissions in that dimension. The tracker records amounts the coordinator supplies. The host remains the source of actual usage and billing.

## Worker context

`handoff TASK` provides the task goal, criteria, context, allowed writes, optional exclusive resources, and evidence from accepted direct dependencies. It includes at most eight direct dependencies with up to four artifact paths each. Long fields and lists have explicit bounds. The `truncated` field names affected fields. Check the plan for any omitted write scope or criteria before assigning work. Dependency evidence comes from completion notes and recorded artifact paths. Review history for the full acceptance record.
