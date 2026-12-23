# Daily practice (stc web, VPS)

<!-- pinned 30 -->

## Start

Starts the practice app on the VPS in the background; it keeps running after you close the terminal.

```
cd ~/projects/self-talk-coach && nohup .venv/bin/stc web > data/stc-web.log 2>&1 &
```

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
pkill -f "stc web"
```

## Logs

Shows the last 30 lines of the app log.

```
tail -n 30 ~/projects/self-talk-coach/data/stc-web.log
```
