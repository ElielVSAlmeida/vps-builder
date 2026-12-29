# Design: Monitoring (phase 4)

Status: **approved by the owner on 2026-12-29** · built after [deploys](2026-12-28-deploys-design.md) · the parts under "To try first" can still change it

Covers M1 to M10, the alerts, R5, R6 and the trial of S4 in [the PRD](../../PRD.md). It is the last phase before version 1.0.

## Intent

The owner gets an email when something is wrong, before a visitor has to tell them, and can then see why. An app that slows down, a deploy that failed or a login that nobody expected must not depend on someone running `bin/verify`.

**It has failed if** an alert that matters never arrives, monitoring can take an app down with it, the collector gives a hacker more rights than they had, or the owner gets so many emails that they stop reading them.

## What the operator does

1. Once, for all servers together: makes two free accounts. Only the owner can do this, because it takes their email address and their agreement to the terms. The setup guide has every click.
   - **At Grafana Cloud,** three tokens:
     - **The server's token** can only send logs and numbers. It cannot read them, or change an alert.
     - **The computer's two tokens** can change alerts and dashboards, and the checks from outside, which Grafana keeps in a service of its own. They stay in `my-servers` and never reach a server, so a hacked server cannot switch off its own alerts.
   - **At Healthchecks.io,** one check. It gives a private web address, which Grafana calls to say "still working".
2. Puts the three tokens, that address and the email address for alerts in `my-servers`, encrypted, and runs `bin/apply`. That sets up all the rest: the collector, alerts, dashboards, checks from outside, and the link between the two services.
3. Reads an email when there is one. Each says what is wrong, on which server and app, and where to look.

## How it works

### On the server (M1, M2, M6, M7)

| Part | What it does | What it may see |
|---|---|---|
| Grafana Alloy, the collector | Sends logs and numbers to Grafana Cloud | The server's log, the containers' log files and one folder with numbers, all read-only |
| `vps-metrics`, a small program of ours | Every 15 seconds writes one file with numbers about containers, backups, deploys and certificates | Docker, as root. It takes no input, and its only network is that of the containers, to ask each app for its health |
| Caddy | Writes one line per request, with the app and the container that answered. The collector counts requests, errors and response times from those | Nothing new |

The collector sends the numbers once a minute. Grafana's free plan counts anything more often as more numbers, and [once a minute is what it includes](https://grafana.com/docs/grafana-cloud/cost-management-and-billing/understand-your-invoice/metrics-invoice/).

**The collector gets no access to Docker.** Its own way to read containers needs [Docker's group or root](https://grafana.com/docs/alloy/latest/reference/components/prometheus/prometheus.exporter.cadvisor/), and either one is full control of the server (C2). That is why our own program writes the numbers down for it.

**If monitoring breaks, the apps do not notice (M6).** The collector is a service of its own with hard limits of 256 MB of memory and a small share of the processor. If Grafana cannot be reached, numbers wait on the disk for two hours. Log lines wait in Docker's own files, which have a limit per container (R1).

### Logs (M4, M5)

- Every line has the name of the server, the app and the container.
- Caddy gives each request an ID and passes it to the app as `X-Request-ID`. If the app writes it in its own log, one search shows the whole story of a request. The app guide already asks for JSON logs, and gets this too.
- Caddy's log leaves out everything after the `?` in an address, cookies and logins, because secrets end up there.
- **Visitor addresses stay complete in the server's log and in Grafana,** for 14 days, so that an attacker or one visitor's problem can be traced. The owner decided this on 2026-12-29. In the 13-month copy they are shortened, as M9 says, in the web server's log and also in the middle of what an app writes. The server's own log keeps them complete in both: its addresses belong to people who log in, or try to, and those are what an investigation needs.
- **Full addresses are personal data at another company.** The setup guide says to choose a region for Grafana that fits where the visitors live, and to name Grafana in the privacy policy.
- Each app may send a limited amount, so one that writes the same error a thousand times a second cannot use up the 50 GB a month for all. Each part of the server's own log has the same limit for itself, so noise never hides a login. An alert says when lines were dropped.

### Alerts

They are files in this repo, and `bin/apply` sends them to Grafana from the operator's computer (M8). `bin/verify` compares them with what is there, and checks that Grafana looked at them in the last minutes.

| Alert | When |
|---|---|
| Site down | The outside check fails for 1 minute |
| Site down for longer | The same for a website that is checked less often: it fails twice in a row |
| App not healthy | Its health address does not answer 200 for 2 minutes |
| Container restarts | 3 times in 10 minutes |
| App short of memory | Above 90% of its limit for 5 minutes |
| Failed deploy | A release was refused or taken back |
| Backup late | The newest complete copy of any part is older than 45 minutes |
| Never backed up | A part has no copy yet, 45 minutes after it was added |
| Restore test failed | The monthly restore test could not load a copy |
| Long-term copy late | Collecting the logs, or uploading them to the storage of the backups, did not work for 6 hours |
| Log lines left out | An app writes more than it may send to Grafana |
| Certificate expires | Within 14 days |
| Token or key expires | The registry token or the Cloudflare certificate, within 14 days |
| Disk almost full | Above 80% |
| Server short of memory | It moves memory to and from the disk for 15 minutes in a row. Linux also parks a little there on servers with plenty of memory, which is no problem |
| No data | Nothing from a server for 5 minutes |
| Numbers missing | The server cannot find out about its containers, backups or releases for 10 minutes, so their alerts would be blind |
| Logs missing | No log line of a server arrived for 30 minutes, for example because this month's logs are used up. Three of the four alerts below would be blind |
| Strange login | Any login through the provider's console or from an address that is no device in the config |
| Failed logins | 5 in 10 minutes |
| Wrong passwords in a row | 3 for `sudo` or in the provider's console, as the server's lockout counts them |
| Failed sudo | 3 prompts in 10 minutes, from the log, which a taken-over account cannot change |

One problem gives one email, a reminder after 12 hours, and one when it is over. The same problem of several apps on one server comes in one email; different problems come separately, because Grafana always keeps them apart unless its settings for the whole account are replaced. A problem that comes and goes counts as one until it was gone for 10 minutes.

**Who watches the alerts?** A free account could be paused or full without anyone noticing. So one alert is always on, and Grafana reports it to a second free service every few minutes. When that report stops, for whatever reason, the second service sends the email. The owner agreed to the second account on 2026-12-29. The free plan of [Healthchecks.io](https://healthchecks.io/pricing/) covers 20 checks, and one is enough. It does not notice when only Grafana's own emails get lost, for example in the spam folder. The trial at the end of the setup guide covers that.

### Checks from outside (M3)

Grafana opens each website from another country. The free plan has [100,000 checks a month](https://grafana.com/pricing/), and one site every minute takes [43,200](https://grafana.com/docs/grafana-cloud/cost-management-and-billing/understand-your-invoice/synthetic-monitoring-invoice/). Two websites are checked every minute, and the others share what is left (decided by the owner on 2026-12-29). `bin/apply` works out how often from the number of websites on all servers together, for a month of 31 days:

| Websites | Two of them | Each of the others |
|---|---|---|
| 1 or 2 | every minute | |
| 3 | every minute | every 5 minutes |
| 4 | every minute | every 10 minutes |
| 5 | every minute | every 15 minutes |
| 6 | every minute | every 20 minutes |

From the third website on, `outside_check: every_minute` in the app's file says which two are the important ones. A third one with that line is refused. Staging copies are not checked from outside, because visitors do not use them.

**The slower check matters less than it seems.** The check from inside the server runs every 15 seconds for every app, so an app that stops or hangs is reported after 2 minutes, whichever website it is. Only the outside check sees a wrong domain setting, an expired certificate at Cloudflare or a server that nobody can reach. For the third website, that email takes 5 to 10 minutes, because one failed check alone can be a short network problem.

### Dashboards

One page for all apps, one for each app and one for the server. They are files in this repo too. In an A/B test the page of an app shows each version on its own: errors, response times and memory. **What visitors do in each version** stays in the app's own database, as decided for deploys.

### The long-term copy (M9, M10)

Grafana Cloud keeps 14 days. The server also writes all log lines and, every 5 minutes, all numbers into one file for each day, as plain JSON lines. Once an hour these go to the same storage as the backups, compressed and with the same protection: encrypted, and a hacked server cannot delete them for good. They stay for 13 months.

`bin/archive ../my-servers web1 2027-01-15` brings one day to the operator's computer, where any program can read it. The three-monthly test (M10) is that command.

It uses the storage, the key and the weekly cleaning of the backups, so there is nothing new to set up. The part that reads the logs cannot read that key or reach the internet, because strangers decide what is in a log.

- **Nothing is removed from the server too early.** A day leaves it only when the last upload of a later day had all of it, because the cleaning keeps the last one of each day. While the storage cannot be reached, up to 3 GB wait on the server.
- **After a server was lost,** the old one and the new one both keep their part of that day, and `bin/archive` puts them together.
- **What can be missing:** the last lines, up to 5 minutes, of a container that a deploy replaces. Grafana has those. And when one container writes more than 250 MB in a day, the rest of that day is left out, with a line that says so.

### How much fits on a server (R1, R2, R6)

There is no safe number of containers. One that waits costs almost nothing, and a busy ClickHouse can fill a server alone. **Memory decides,** and R2 already refuses apps whose limits add up to more than the server's memory minus 1 GB.

New: a warning, never a refusal, when a server has more apps than processors minus one (decided by the owner on 2026-12-29). Databases, background jobs and A/B versions do not count as apps. `bin/apply` and the dashboard also show how much memory is still free to give away.

An example for 4 vCPU and 8 GB. The limits are estimates, and the dashboard shows what an app really uses:

| App | Containers | Limits together |
|---|---|---|
| With PostgreSQL 1 GB, ClickHouse 2 GB, Redis 128 MB, a background job 256 MB and the app 512 MB | 5 | 3.9 GB |
| With PostgreSQL 512 MB, Redis 64 MB, a background job 256 MB and the app 512 MB | 4 | 1.3 GB |
| The same again | 4 | 1.3 GB |
| **Together** | **13** | **6.5 GB of about 6.7** |

That is full: a staging copy or a second A/B version would not fit any more.

### Load test and secrets (R5, S4)

- **Load test:** the example app with PostgreSQL, on a test machine as small as the smallest supported server. It records how many visits a second it handles before answers take longer than half a second. A real server is slower or faster, so the setup guide tells how to repeat it there.
- **Secrets:** a test replaces every secret the way the setup guide says, one after the other. After each one, the new one has to work and the old one must not.

## Approaches considered

**Numbers about containers**

- **Our own small program that writes a file (chosen).** About as much code as one of the backup parts, and nobody gets new rights.
- **The collector as root, or in Docker's group.** Nothing to write, but a mistake in a large program that talks to the internet would then be a mistake with full control.
- **A filter in front of Docker's socket.** One more program to trust, and [long log streams break behind it](https://github.com/grafana/alloy/issues/4246).

**The containers' logs**

- **Read Docker's files (chosen).** The limits per container stay as they are (R1).
- **Send them all through the server's own log.** Easier to read, but all containers would then share one limit, so a noisy app could push out the lines about logins.

**The long-term copy**

- **Our backup program (chosen).**
- **The collector writes it.** Less code, but the part that writes files is [still a preview](https://grafana.com/docs/alloy/latest/reference/components/otelcol/otelcol.exporter.file/), and the one for storage is experimental.

**Where alerts are decided**

- **In Grafana Cloud (chosen).** A server that is down cannot send an email about it.
- **On a server of our own.** No limits, but it costs money and needs looking after, and then something has to watch that server.

## How it is tested

The second test machine plays Grafana Cloud, with the open source versions of the same programs and a mailbox. Every alert in the table is triggered on purpose, and the test waits for the email. Two more tests matter most: the collector is stopped, or gets more logs than it can send, and the apps do not notice; and with the collector's rights, nobody can read a secret or talk to Docker.

`bin/verify` gets a check for each part, as always.

**Cannot be tested here:** Grafana Cloud itself, its checks from outside and the second service. The setup guide ends with a trial of three alerts on the real server.

## Checked so far

- [x] **The free plan has room:** 10,000 series of numbers, 50 GB of logs a month and 14 days. A server with ten apps needs roughly 1,000 to 2,000 series. That is an estimate.
- [x] **Memory (M7):** with 1,200 series and 100 log lines a second, the collector needed 70 MB. Its program file takes another 230 MB, which Linux can drop when memory gets short. Measured for one minute on the owner's computer, not yet with a hard limit.
- [x] **Names in the log files:** Docker can write the container's name next to each line, so nobody has to ask Docker for it.
- [ ] **Alerts on the free plan:** Grafana's documentation says up to 500 rules. No page gives a limit for emails.
- [ ] **Paused accounts:** no page says what happens to a free account that nobody visits. [An old incident](https://status.grafana.com/incidents/pv1f3xkqccnr) shows that Grafana treats inactive ones differently. This is why the second service matters.

## To try first, on the test server

1. The collector with a hard limit of 256 MB for an hour, with ten containers.
2. The collector reads the log files and nothing else, without root and without Docker's group.
3. Grafana takes alerts and dashboards from files, and reports a change that someone made by hand.
4. What the numbers and logs of one hour weigh in the long-term copy.

## Risks

- **Too many emails** are as bad as none. The limits in the table are a start, and they are settings.
- **The free plan can change or end.** Everything is in files and open formats, and the collector can send to another service (M8).
- **A hacked server can send wrong numbers about itself.** It cannot stop the check from outside, or take back what it already sent.

## Decisions

The owner approved this design on 2026-12-29, with the answers above. The PRD changed with it: M3, the list of alerts, the free plan's limits, and the new rule R6.
