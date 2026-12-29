The nightly backup failed three times this week: it runs out of disk space at 02:10, while the image export is still writing.

**What happens**

1. At 02:00 the export writes about 40 GB of temporary files to `/data/tmp`.
2. At 02:05 the backup starts on the same disk and needs 25 GB. Only 50 GB are free.
3. The export deletes its files at 02:40, so by morning the disk looks fine.

I read the sizes from the logs of the last three nights. I haven't run the two jobs together to confirm it.

**Two ways to fix it**

- Start the backup at 03:00. It's one line in `jobs.yaml`, and nothing else changes.
- Move the export's files to `/scratch`, which has 200 GB free. Safer if the export grows, but the export needs a restart.

Shall I move the backup to 03:00?
