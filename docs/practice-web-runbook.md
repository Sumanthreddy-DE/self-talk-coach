# Daily practice (stc web, VPS)

<!-- pinned 30 -->

## Start

Starts the practice app on the VPS in the background; it keeps running after you close the terminal.

```
cd ~/projects/self-talk-coach && nohup .venv/bin/stc web > data/stc-web.log 2>&1 &
```

## Start by itself

Starts the app after a crash and after a server restart. Stop a running copy first (see Stop).

```
cd ~/projects/self-talk-coach && cp scripts/stc-web.service ~/.config/systemd/user/ && systemctl --user daemon-reload && systemctl --user enable --now stc-web
```

After that, use `systemctl --user restart stc-web` or `systemctl --user stop stc-web` in place of
the Start and Stop commands. It runs without a login only when `loginctl enable-linger` is set.

## Open

Prints the address to open in the laptop or phone browser (Tailscale must be on).

```
tailscale serve status | grep 8791
```

## Check

Prints 200 when the app is running.

```
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8791/
```

## Stop

Stops the app.

```
kill "$(ss -ltnp | grep 127.0.0.1:8791 | grep -oP 'pid=\K[0-9]+')"
```

## Password

Sets the password for the page and signs out every device. No restart needed.

```
cd ~/projects/self-talk-coach && .venv/bin/stc web-password
```

## Public address

Set the password first. Then add an A record for the name that points to this server, and this
block to `/etc/caddy/Caddyfile` (17MB is enough for the longest recording):

```
practice.example.com {
	request_body {
		max_size 17MB
	}
	reverse_proxy 127.0.0.1:8791
	header -Server
}
```

Then check and load it.

```
sudo caddy validate --config /etc/caddy/Caddyfile && sudo systemctl reload caddy
```

## Logs

Shows the last 30 lines of the app log.

```
tail -n 30 ~/projects/self-talk-coach/data/stc-web.log
```
