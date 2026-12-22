# Windows loader resource lifetime checks

These are offline regression test proposals based on source inspection. Neither a gameplay leak rate nor a cause for a particular crash has been established. Use a small Windows harness with throwaway allocations, temporary files and no client, account or network dependencies.

## Detached workers

In `loader/src/shim_pthread.c`, join closes the worker handle and frees the thread record. Detach only sets a flag. Normal worker return runs thread-local destructors without releasing the detached handle or record.

1. Warm up a joined worker. Capture live thread, handle and outstanding record counts.
2. Run bounded batches of short workers in four cases. Join normally, create detached, detach while blocked on a test event, and detach after the worker finishes. Use a harness-owned completion signal and close all harness handles before sampling.
3. Check that the joined result survives and registered destructors run. After quiescence, require one close per successful creation and no outstanding records above baseline. Include thread creation failure.
4. When fixing ownership, account for a worker completing before its creator publishes the handle. A worker freeing its own record unconditionally on return would race the creator and joiner.

## Mapping capacity

In `loader/src/shim_mem.c`, `maps_add` has no failure result when the fixed table fills. A subsequent unmap can report success without finding a record.

1. In an isolated test build, use a small table. Fill it with single-page mappings and request one more. Test anonymous memory and temporary file views separately.
2. Require the extra request either to fail without retaining a reservation or to remain tracked and releasable. Verify each full release with the OS and reuse every slot.
3. Check partial releases separately. Record reserved and committed bytes independently. Decommitting a page need not release the surrounding reservation.

## Interpreting a soak

Compare the same settled point in each cycle against an idle run of equal duration. Exclude startup warmup. Track process private bytes, outstanding records, handles and threads separately. A plateau alone does not establish a leak. A persistent rise in handles with flat live thread counts warrants tracing ownership. Repeat in a fresh process before attributing growth to a specific path.
