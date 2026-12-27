# Task transfers and cloud runs

## Hand off tasks between devices

A transfer copies tasks into the receiving backlog. Each board keeps its own assignments and permissions. The source can still be running work.

1. On each Mac, open **Project settings → Environment → Check environment** as Coordinator. Verify the account, project, and folder. The project names must match.
2. On the receiver, choose **Import tasks**. Send the receiving code through a trusted channel.
3. On the source, choose **Export tasks**, enter the code, and select unfinished tasks. Review names, criteria, status, and board codes before sharing the JSON. Select **Track this handoff** if you want progress reports.
4. Verify the sender separately. On the receiver, compare both codes, the reference, and the preview. Confirm within two minutes. Each copy supports up to 100 tasks and 64 KiB. Older untargeted exports lack a destination check.
5. If the import is interrupted, use **Check records** to compare the reference and selected tasks before retrying.

For a tracked transfer, use **Check records → Report progress** on the receiver. Share the report with the sender for review under **Destination reports**. Saving it leaves the source task unchanged.

Authorize execution separately. Check the original thread, working directory, run ID, exit status, and output on the receiving Mac. A queue receipt confirms submission only.

## Run a task in the cloud

Check the signed-in account, environment, repository access, working folder, and cost. Inspect the message and any sample text for sensitive data. The environment can access resources granted by the host.

1. In **Cloud runs → New request**, select a destination and one task.
2. Select **Preview request**. If the contents and target are correct, choose **Send once to cloud** within two minutes. The CLI sends the message from an empty temporary repository. The local checkout stays on your Mac.
3. Choose **Refresh record** and match the run ID with the host. Compare commands, exit status, and output. A final reply alone can leave commands unverified. Results stay on the board for review.

If a connection drops, check the original run. **Needs verification** blocks another submission. For **Not submitted**, confirm startup failed before preparing a new request. See [Recover a failed run](../RECOVERY.md#recover-a-failed-run).

## Manual handoff

Choose **Manual handoff** and **Prepare handoff** to save the request locally. Send the message once through an approved channel. Close an unused request only if you never shared it.

Use **Receipt format** to prepare a report with the original run ID, state, and result. Enter the ID separately, paste the JSON, and choose **Check receipt**. The checksum verifies consistency. Confirm execution independently at the destination.

Receipts expire after seven days. If the last reported state was queued or running, verify that the original run ended before choosing **Close expired request**. This frees the task and retains its receipt. It cannot cancel remote work or mark the task complete.

## Transfer original files manually

1. Choose **Manual handoff with files**. Supply the original run ID for an existing session or leave it blank for a new one. Review up to 32 files totaling 64 MiB. The tab holds the bytes. The board records size, type, and SHA-256.
2. Preview and prepare the handoff. Choose **Save copy** for each file. Send the copies under their assigned names with the message. If the tab closes, reselect the same originals in order.
3. Open **Check files at the destination**. Review the Python example before running it alongside the files in the execution directory. A browser preview alone can’t confirm delivery there.
4. Compare the run and environment IDs, file measurements, command exit status, and result before saving the receipt. Use `running` for file checks alone. A completed report requires all originals and a zero exit status.
