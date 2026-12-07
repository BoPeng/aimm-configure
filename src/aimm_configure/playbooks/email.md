# Email: how email is sent

An `[email.<name>]` section is a way to send email (its plugin is its `type`; some are chosen
by the section's name). Use the starter section of its plugin for a new one. Who receives it
(an address) belongs in `[user]`, unless the plugin sends to an address of its own. Secrets
are only references to environment variables.
