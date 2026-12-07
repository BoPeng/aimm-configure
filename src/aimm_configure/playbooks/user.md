# Users: who is notified

Without a user section, the configuration has one user, who receives every `[email.*]` and
`[notification.*]` section; add one only for what that cannot say. `[user]` holds that user's
options; `[user.<name>]` adds named users, each with their own. A user section says who
receives (the recipient options of the installed channels, such as an email address), which
sections they receive (`notify_with`, as `email.<name>` or `notification.<name>`; all of them
if unset) and `remind`. An item or marketplace names whom to tell with `notify` (everyone if
unset). How messages are sent belongs in the email and notification sections.
