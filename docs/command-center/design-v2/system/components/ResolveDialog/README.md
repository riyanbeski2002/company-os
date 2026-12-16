The confirm dialog for the one write in the app: it shows the exact argv the server will run, in the folder it will run in.

**You provide** the `{argv, cwd}` the server returned from `POST /api/resolve` with `dry_run: true`, plus the repo name and the option text the user picked. The client never builds argv itself, so what is shown is what runs.

**Composition.** `cc-dialog` overlay, `cc-dialog__sheet` at `size-dialog` on `shadow-dialog`, a `cc-kv` list for repo, option and folder, a `cc-code` block for the argv, and `cc-dialog__foot` with Cancel then Run. Run is `cc-btn--run`.

**Do**
- Print argv one token per line. Joining it with spaces invites someone to read shell quoting into a list that no shell ever sees.
- Keep Run disabled until the user has clicked or tabbed into the dialog; the click that picked the option must not carry through.
- Trap focus, make Cancel the first tab stop, and close on `Esc`.
- Treat a 200 with `ok: false` as a result: keep the dialog open and print `exit` and `last_line`.

**Don't**
- Don't let Run change width when the spinner appears.
- Don't block the rest of the page while the command runs; polling continues behind the dialog.
- Don't open a second dialog. One resolve runs at a time, and this is the app's only modal.
