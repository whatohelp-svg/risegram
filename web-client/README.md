# FlyGram Web A

The pinned GPL Web A client builds with the FlyGram server's configured key and uses the existing MTProto accounts on DC2. The Railway bot/API image serves it at `/web/` and bridges browser WebSocket traffic at `/apiws`. Set `RISEGRAM_WEB_ENABLED=0` on the bot/API service to pause the bridge. The proxy checks the incoming browser origin and opens the private upstream connection without forwarding browser headers.

The layer 230 wallet extension requires the server to advertise internal GRAM transfers with password approval. It issues the temporary proof through the native SRP flow. The frontend displays an unavailable state when the server disables transfers. The MTProto server requires a wallet state directory and zero per-account GRAM starting grant. Review existing promotional credits before enabling transfers.

GitHub Actions builds a downloadable Web A artifact. Its app identifiers and host are wired to the FlyGram test client. Check login, message synchronization and gift purchases with a test account before treating the client as stable.
