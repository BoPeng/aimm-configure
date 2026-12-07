# Notifications: how messages are sent

A `[notification.<name>]` section is a way to send messages (its plugin is its `type`). Use
the starter section of its plugin for a new one. Who receives the messages (an address, a
chat id) belongs in `[user]`, not here. Secrets are only references to environment variables.
