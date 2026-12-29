# Dashboard settings

## Aliases and contacts

Select **New Custom Alias**, enter a prefix and select at least one
mailbox. Select **Create** or press Ctrl+Enter to submit the form.
On an alias card, **More** opens the display name and mailbox controls.
Notes and display names save when you leave the field.

Open **Contacts** to control individual senders. A switch in the on
position allows that sender to reach the alias, subject to other mail
rules. While a change is being saved, the switch is unavailable. If a
request fails, the previous setting reappears. Refresh to confirm the
server state before trying again.

## Sender blocking

Open **Settings → Sender blocking**. Enter a domain such as `example.org`,
choose the scope and select **Block domain**. The rule applies across your
aliases. Add `news.example.org` separately if you also want to block that
subdomain.

| Scope | Addresses checked | Existing contacts |
| --- | --- | --- |
| **All senders** (default) | The SMTP envelope sender, which can differ from the From address you see | Matching messages are blocked even for contacts you already have. |
| **New contacts only** | Either the envelope sender or the visible From address | Existing contacts keep their settings. New matches become blocked contacts. |

For example, a newsletter from `news@example.org` may use
`returns@mailer.example.net` for bounced messages. An **All senders** rule
for `example.org` would miss that envelope. A **New contacts only** rule
for `example.org` checks the visible address when the contact is created.

**Advanced sender patterns** lets you match part of an address using a
regular expression. For example, `^no-?reply@` matches addresses beginning
with `noreply@` or `no-reply@`. These patterns apply to new contacts.

To undo a rule, select **Remove** beside it in **Your sender rules**.
Changes to new-contact rules can take up to five minutes to reach mail
workers. Unblock previously blocked contacts separately in the alias's
contact list. Administrator rules are shown separately.

Under **Response to blocked mail**, choose **Ignore** to accept mail without
forwarding it or **Reject** to tell the sender the alias does not exist.
This preference also affects disabled aliases and blocked contacts.

## Dark mode

Select the moon in the dashboard header to switch to dark mode. Select the
sun to restore the light theme. You can also focus the button with Tab and
press Enter or Space. The preference lasts 30 days in this browser and
applies to the sign-in page too. Clearing cookies restores the light theme.
