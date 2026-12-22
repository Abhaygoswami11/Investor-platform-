# Investra

## Run locally

From the project directory, start the backend and static site server:

```powershell
py -3 .\backend\server.py
```

Open `http://127.0.0.1:8000`. To use the site on a phone or another computer on
the same trusted Wi-Fi, open the `On your local network` address printed by the
server. Keep the terminal running while you use the site.

The server creates any new feature tables in the existing SQLite database when
it starts.

## Features

- Editable member profiles, member discovery, and rule-based opportunity
  recommendations
- Opportunity search by category, industry, keywords, location, funding stage,
  currency, and budget
- Saved opportunities and an in-app notification inbox
- Private messages between members after a connection request is accepted
- Manual profile-verification requests and profile reports
- Founder deal rooms with public summaries and connection-restricted details

Deal rooms are text-only; file uploads and email delivery are not configured.
Recommendations use profile and account-type matches, not an external AI service.

## Enable moderation

Create the moderator's account first. Stop the server, then set the moderator
account's email before restarting it in the same PowerShell window:

```powershell
$env:INVESTRA_ADMIN_EMAIL = "moderator@example.com"
py -3 .\backend\server.py
```

That account will see the verification and report review queue on its dashboard.
The environment variable applies only to that PowerShell window.

## Security note

This built-in server is intended for local development and trusted local
networks. It uses HTTP and does not provide production-grade deployment
protections. Do not expose it directly to the public internet.
