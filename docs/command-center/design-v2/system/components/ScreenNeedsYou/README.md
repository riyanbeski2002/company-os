The full queue and the resolve dialog, which together are the only place the app writes anything.

**You provide** `inbox[]` from the portfolio payload and, after an option is picked, the `{argv, cwd}` from the dry run.

**Layout.** The queue on the left under its two `cc-section` groups, blocking then other. The dialog is shown here beside the queue so the two can be reviewed together; in the app it is a modal over the page.

**Do**
- Expand the top item and leave the rest folded.
- Name the repo in the dialog title and again in its key list, because the command runs with that repo's cwd and `COMPANY_ROOT`, not the app's.
- Say in the dialog, in one line, that one resolve runs at a time.

**Don't**
- Don't let a second escalation be resolved while one is running.
- Don't sort by anything but blocking-then-oldest until an impact count is real and labelled.
