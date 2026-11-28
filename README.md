# Sphagn-ordle as a Discord bot

Workflow: **build games on your PC -> upload only the bundle to the bot -> invite the bot to your server.**
The bot never sees your photo library, only the images inside the games you generated.

## 1. Generate the games (on your PC, next to app.py)
Put `make_games.py` and `wordle_core.py` in the same folder as `app.py`, `index.html` and `atlas.db`, then:

    python make_games.py              # 400 games -> discord_games\ (games.json + images\)
    python make_games.py --zip        # also writes discord_games.zip for uploading
    python make_games.py --size 1200 --quality 78   # smaller files

- Never uses `calphotos` or `Herbarium_Accessions` (change with `--exclude`). Everything else is fair game.
- Skips images in folders whose name marks the ID as uncertain ("most likely", "?", "cf", ...).
- Each game = one species + its views (Plant Live, Branch, Branch Leaf, Branch Cortex, Branch Leaf Section,
  Stem Leaf, Stem Cortex). A species needs at least 3 of the views (`--min-stages`).
- For each view, a species' first game prefers your favourites (★), otherwise a random matching image. Later games
  for the same species use the least-used images so the 400 games vary. Identical games are never repeated, so if you
  have few images per species you may get fewer than 400; the script tells you.
- Images are resized (default 1400 px), saved as JPEG, and **all metadata (GPS, camera, dates) is stripped**.
- No re-rolls: the bot just reveals the next image after each wrong guess (you get 7 guesses).

## 2. Create the bot in Discord
1. https://discord.com/developers/applications -> **New Application** (name it e.g. "Sphagn-ordle").
2. **Bot** tab -> **Reset Token** -> copy it (keep it secret; anyone with it controls the bot). No privileged intents needed.
3. **OAuth2 -> URL Generator**: scopes `bot` and `applications.commands`; bot permissions: *View Channels, Send Messages,
   Attach Files, Embed Links*. Open the generated URL and add the bot to your server.
4. (Optional) On the Bot tab turn **Public Bot** off if only you should be able to add it to servers.
   Discord only requires "verification" once a bot is in 75+ servers.

## 3. Run the bot
Files needed where the bot runs: `bot.py`, `bot_store.py`, `wordle_core.py` and the `discord_games` folder.

    pip install -U discord.py
    set DISCORD_TOKEN=your-token-here          (cmd)       $env:DISCORD_TOKEN="your-token-here"   (PowerShell)
    set DISCORD_GUILD_ID=123456789012345678    (optional: your server id -> commands appear instantly while testing)
    python bot.py

It must stay running to answer. Options: your own PC (off when the PC is off), or a small always-on machine
(Raspberry Pi, or a cheap VPS): copy the files above plus the unzipped `discord_games`, and run it with a service
manager / `screen` so it restarts. State (running rounds, games already played, leaderboard) lives in `bot.db` and survives restarts.

## Commands
- `/sphagnordle` start a round in the channel (everyone in the channel plays it together)
- `/guess species:...` guess with autocomplete; a right-section guess gets a yellow hint, a wrong one is shown with its section
- `/images` re-show the images revealed so far, `/giveup`, `/leaderboard`
- The bot never repeats a game on a server until all 400 have been played.

## Notes
- Anyone in the channel can save the images, as with any image posted in Discord. Only the generated games are ever uploaded.
- Discord's image viewer zooms but has no pan/compare like the web quiz. If you later want the full zoom/pan
  experience inside Discord, the same bundle can drive a Discord *Activity* (an embedded web app); that needs HTTPS hosting.
- I could not connect to Discord from my environment, so `bot.py` was tested with a stand-in for the Discord library
  (game logic, state, scoring, autocomplete), not against the live service. Expect to fix small API details on first run.
