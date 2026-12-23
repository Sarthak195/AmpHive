# Cloudflare and mail: speed and support@amphive.app

About ten minutes of clicking, plus short waits. Nothing here costs money. You need
the Cloudflare login, your own mailbox, and the Gmail account the app sends from.
Do the parts in order.

## 1. Speed: switch the two web names to DNS only

**Better:** from India on 2026-12-23 a request took 0.52 to 0.76 s through
Cloudflare and about 0.09 s straight to the server.

**Lost:** Cloudflare's attack filtering, edge cache and traffic statistics for these
two names, and the IPv6 addresses Cloudflare answers with (the server is reached over
IPv4). The server's address is already public through `mqtt` and `fw`.

**Nothing should break** (checked in the repo and against the server on 2026-12-23):

- Visitor address: Caddy believes `CF-Connecting-IP` only from Cloudflare's ranges.
  A direct visitor gets their own address, and `backend/services/rate_limit.py`
  still sees two proxy hops. Leave the Caddyfile alone, so switching back works.
- Security headers come from Caddy and nginx and are the same on a direct request.
- WebSockets: a direct Socket.io upgrade answers `101 Switching Protocols`.
- Service worker: `sw.js` now reaches the browser with the server's `no-cache`,
  which Cloudflare was replacing with a 4 hour cache.
- Certificates: browsers will see the server's own Let's Encrypt ones. `cpo` runs to
  31 January 2027, `amphive.app` to 1 February 2027. Caddy renews them by itself,
  over port 80, or also over port 443 once DNS only.
- Cloudflare rules: the site depends on none. Any rule you made for these two names
  stops applying.

### Clicks

1. [dash.cloudflare.com](https://dash.cloudflare.com/), pick `amphive.app`, then
   **DNS** > **Records**.
2. Check that `amphive.app` and `cpo` each have one `A` record with `130.210.102.12`
   and no `AAAA` record. If not, stop here.
3. On the `amphive.app` record: **Edit**, turn **Proxy status** off (grey cloud,
   "DNS only"), **Save**.
4. Do the same for `cpo`. Change no other record.

### Check (after 5 minutes)

In PowerShell:

```powershell
nslookup amphive.app 1.1.1.1
nslookup cpo.amphive.app 1.1.1.1
curl.exe -sI https://amphive.app/
curl.exe -s -o NUL -w '%{time_total}\n' https://amphive.app/api/status
```

Expect `130.210.102.12` for both names, `Server: nginx` with no `CF-RAY` line, and a
time near 0.1 s. Then sign in on both sites.

Optional, on the server (log in as in part 3, step 1): load the site, then run this.
The last quoted value on each line should be your own public address, not one
starting with `172.`.

```bash
cd /home/ubuntu/amphive-relay
sudo docker compose -f docker-compose.relay.yml logs --since 5m frontend | tail -n 5
```

**Around 5 January 2027**, check that the certificates renewed (Git Bash, works
proxied or not):

```bash
for h in amphive.app cpo.amphive.app; do
  echo | openssl s_client -connect 130.210.102.12:443 -servername $h 2>/dev/null |
    openssl x509 -noout -subject -enddate
done
```

Expect dates in April 2027. If they still say January or February, read
`sudo docker compose -f docker-compose.relay.yml logs caddy` on the server.

**Switch back:** the same two records, turn **Proxy status** on (orange cloud).

## 2. Receiving support mail: Cloudflare Email Routing

It works whether the web names are proxied or not: it uses `MX` and `TXT` records,
which are never proxied. It adds three `MX` records on `amphive.app`
(`*.mx.cloudflare.net`), an SPF `TXT` record and a DKIM `TXT` record at
`cf2024-1._domainkey`. It forwards mail; it keeps no mailbox.

1. Cloudflare dashboard: **Compute** > **Email Service** > **Email Routing** >
   **Destination Addresses**. Add your mailbox, open the mail Cloudflare sends and
   select **Verify email address**.
2. **Email Routing** > **Onboard Domain** > `amphive.app`, review the records,
   **Done**. Use Email Routing only, not Email Sending.
3. Open `amphive.app` there, **Routing Rules** > **Create routing rule**: pattern
   `support`, action **Send to an email**, destination your mailbox, **Save**. Repeat
   for `hello` and `postmaster`. Leave the catch-all off.
4. **DNS** > **Records**: there must be exactly one `TXT` record on `amphive.app`
   that starts with `v=spf1`. Edit the one that was already there to read:

   ```
   v=spf1 include:_spf.mx.cloudflare.net include:_spf.google.com ~all
   ```

   If Cloudflare added a second one, it is locked: unlock it under **Email Routing** >
   **Settings** > **DNS records**, then delete it.

Leave the DMARC record as it is. Its reports (XML attachments) will now reach you
through `postmaster@`.

**Check** (after 5 to 15 minutes):

```powershell
nslookup -type=MX amphive.app 1.1.1.1
nslookup -type=TXT amphive.app 1.1.1.1
```

Then send one mail to each of the three addresses, from an account other than your
destination mailbox, and look in Spam too.

The server's alert mails go to `support@` unless `ALERT_TO` or
`OPERATOR_ALERT_EMAIL` names another address. If your destination is the same Gmail
account that sends them, Gmail may not show them in the Inbox. In that case set
`ALERT_TO` in the server's `ops.env` to another mailbox.

## 3. Sending as support@amphive.app

The app sends through Gmail. Gmail keeps `support@amphive.app` as the sender only if
it is a confirmed **Send mail as** address in that account.

Google's help page, updated 16 December 2026, says **Send mail as** for your own
domain stays. Older notices said it would end in January 2027.

1. Find the account. From the repo folder, log in to the server:

   ```bash
   ssh -i $HOME/.ssh/oci_amphive -o IdentitiesOnly=yes -o UserKnownHostsFile=deploy/config/prod_known_hosts -o StrictHostKeyChecking=yes -o ConnectTimeout=15 ubuntu@mqtt.amphive.app
   grep -E '^SMTP_(HOST|USER|FROM)=' /home/ubuntu/amphive-relay/.env
   ```

   Expect `smtp.gmail.com`, a Gmail address (the account to use below) and
   `support@amphive.app`.
2. Sign in to that account on a computer: gear icon > **See all settings** >
   **Accounts and Import** (or **Accounts**) > **Send mail as**.
3. `support@amphive.app` was confirmed there on 18 August 2026
   ([mail_server.md](mail_server.md)), so it is probably still listed. If it is, and
   not marked unverified, open **edit info**. If its mail server is
   `mail.amphive.app` (deleted), change it to the SMTP settings in step 4.
4. If it is not listed: **Add another email address**, name `AmpHive`, address
   `support@amphive.app`, leave **Treat as an alias** ticked, **Next Step**. When
   asked for SMTP: server `smtp.gmail.com`, port `587`, TLS, username the full Gmail
   address, password a new
   [app password](https://myaccount.google.com/apppasswords) (needs 2-Step
   Verification). Gmail then mails `support@`; open that mail in your destination
   mailbox (check Spam) and click the link (or enter the code).
5. Only if `SMTP_FROM` in step 1 was something else: on the server, set
   `SMTP_FROM=support@amphive.app` in `.env` and restart the backend:

   ```bash
   cd /home/ubuntu/amphive-relay
   sudo nano .env
   sudo docker compose -f docker-compose.relay.yml up -d --no-build backend
   sudo docker compose -f docker-compose.relay.yml exec frontend nginx -s reload
   ```

**Test.** On <https://amphive.app/forgot-password>, ask for a reset for an account
whose address is a Gmail mailbox other than the sending one. Open the mail, then
**More** > **Show original**. Expect:

| Line | Expect |
|---|---|
| From | `support@amphive.app`. A Gmail address here means step 3 or 4 is not done. |
| SPF | PASS, for the Gmail address, not for amphive.app |
| DKIM | PASS, domain `gmail.com` |
| DMARC | FAIL |

DMARC fails because it needs SPF or DKIM to pass **for amphive.app**, and in this
setup both vouch for gmail.com. `p=none` asks receivers to do nothing about that, so
the policy rejects nothing, but a spam filter may still put the mail in Spam. The
Gmail address stays visible in the headers.

**Keep `p=none`.** With `quarantine` or `reject`, your password reset mails would be
junked or refused, and so would the server's alerts to `support@`.

## 4. Do not

- Never proxy `mqtt` or `fw`: MQTT is not web traffic, and the gateway's firmware
  download fails through Cloudflare.
- Never add a "cache everything" rule: it could serve old pages, or one user's data
  to another, as soon as a name is proxied.

## Documentation used

- [Cloudflare: proxy status](https://developers.cloudflare.com/dns/proxy-status/)
- [Cloudflare: edit DNS records](https://developers.cloudflare.com/dns/manage-dns-records/how-to/create-dns-records/)
- [Cloudflare: default cache behaviour](https://developers.cloudflare.com/cache/concepts/default-cache-behavior/)
- [Cloudflare Email Service: route emails](https://developers.cloudflare.com/email-service/get-started/route-emails/)
- [Cloudflare Email Service: domain records and SPF](https://developers.cloudflare.com/email-service/configuration/domains/)
- [Cloudflare Email Service: routing rules](https://developers.cloudflare.com/email-service/configuration/email-routing-addresses/)
- [Cloudflare Email Service: postmaster (forwarding and DMARC)](https://developers.cloudflare.com/email-service/reference/postmaster/)
- [Gmail: send from a different address](https://support.google.com/mail/answer/22370)
- [Gmail: changes to third-party account support](https://support.google.com/mail/answer/17101213)
- [Gmail: SMTP server settings](https://support.google.com/mail/answer/7104828)
- [Google: app passwords](https://support.google.com/accounts/answer/185833)
- [Gmail: show original headers](https://support.google.com/mail/answer/29436)
- [Google: DMARC alignment](https://knowledge.workspace.google.com/admin/security/set-up-dmarc#dmarc-alignment)
- [Caddy: certificate challenges](https://caddyserver.com/docs/automatic-https)
- [Caddy: trusted proxies](https://caddyserver.com/docs/caddyfile/options#trusted-proxies)
