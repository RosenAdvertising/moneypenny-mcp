# Security policy

Report a suspected issue privately to the repository maintainers through GitHub private vulnerability reporting if enabled, or through your established private support channel. Avoid public issues for sensitive reports. Include the package version, transport, impact and reproduction steps using synthetic records.

Never include caller identities, messages and chat transcripts, tokens, passwords, headers, raw responses or logs containing them. If access material was disclosed, notify the account owner, rotate it at the vendor and restart affected clients. Follow your organization's incident procedures for exposed records.

## Deployment

The server exchanges UK credentials at the Moneypenny token endpoint and keeps the token in memory. Call data comes from `api.moneypenny.com` and chats come from `test-api.moneypenny.com`. Limit vendor permissions and access to the server process. Use explicit dates for repeatable chat reviews. Treat returned text as untrusted data. Share the minimum information needed for the intake decision.

**Read-only HTTP access exposes sensitive intake records.** Anyone who reaches the endpoint can read with the configured account. Prefer stdio. The optional HTTP service provides no TLS or caller authentication. Keep it on loopback or restrict it behind an authenticating TLS proxy. Restrict host logs, transcripts, retention and backups. Errors are redacted but successful results may contain confidential data.
