#!/usr/bin/env python3
"""
Sphagn-ordle Discord bot (discord.py 2.x). Serves only the games in the bundle made by make_games.py.

    pip install -U discord.py
    set DISCORD_TOKEN=...            (Windows cmd)   or   $env:DISCORD_TOKEN="..."   (PowerShell)
    python bot.py

Commands:  /sphagnordle  start a round in this channel      /guess species:...   make a guess (autocomplete)
           /images       show the images revealed so far    /giveup               reveal the answer
           /leaderboard  wins on this server
Everyone in the channel plays the same round together; each wrong guess reveals the next image.
"""
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import List

try:
    import discord
    from discord import app_commands
except ImportError:
    sys.exit("discord.py is required:  pip install -U discord.py")

from bot_store import BotStore
from wordle_core import MAX_GUESSES, Taxonomy, apply_guess, images_shown, new_state, normalize_guess, short

HERE = Path(__file__).resolve().parent
GAMES_DIR = Path(os.environ.get("GAMES_DIR", HERE / "discord_games"))
BUNDLE = json.loads((GAMES_DIR / "games.json").read_text(encoding="utf-8"))
GAMES = {g["id"]: g for g in BUNDLE["games"]}
SPECIES = BUNDLE["species"]                                  # name -> section
SPECIES_NAMES = sorted(SPECIES)
TAX = Taxonomy([[sec, n.split(" ", 1)[1], "", "", 0] for n, sec in SPECIES.items()])
TAX.syn = dict(BUNDLE.get("synonyms", {}))
STORE = BotStore(os.environ.get("BOT_DB", HERE / "bot.db"))
LOCKS = {}


def get_token():
    t = os.environ.get("DISCORD_TOKEN")
    if not t and (HERE / "discord_token.txt").exists():
        t = (HERE / "discord_token.txt").read_text().strip()
    if not t:
        sys.exit("Set the DISCORD_TOKEN environment variable (or put the token in discord_token.txt).")
    return t


def lock_for(channel_id):
    return LOCKS.setdefault(channel_id, asyncio.Lock())


def scope_of(interaction):          # leaderboard / "already played" are per server (or per DM)
    return interaction.guild_id or interaction.channel_id


def image_file(game, idx):
    img = game["images"][idx]
    slug = img["label"].lower().replace(" ", "_")
    return discord.File(str(GAMES_DIR / "images" / img["file"]), filename=f"{idx+1}_{slug}.jpg")


def history_text(state):
    lines = []
    for g in state["guesses"]:
        if g["kind"] == "right":
            line = f"✅ **{short(g['species'])}**"
        elif g["kind"] == "close":
            line = f"🟨 {short(g['species'])} — right section: **{g['section']}**"
        else:
            line = f"⬛ {short(g['species'])}" + (f" ({g['section']})" if g["section"] else "")
        if g.get("user"):
            line += f" · {g['user']}"
        lines.append(line)
    return "\n".join(lines)


def round_embed(game, state, idx, headline=None, color=0x2F6B3A):
    n = len(game["images"])
    e = discord.Embed(title=f"Sphagn-ordle #{game['id']}", description=headline or "Which Sphagnum species is this? Use `/guess`.", color=color)
    if idx is not None:
        e.add_field(name=f"Image {idx+1}/{n}: {game['images'][idx]['label']}", value="​", inline=False)
        img = game["images"][idx]
        e.set_image(url=f"attachment://{idx+1}_{img['label'].lower().replace(' ', '_')}.jpg")
    h = history_text(state)
    if h:
        e.add_field(name=f"Guesses ({len(state['guesses'])}/{MAX_GUESSES})", value=h, inline=False)
    return e


class Atlas(discord.Client):
    def __init__(self):
        super().__init__(intents=discord.Intents.default())
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self):
        gid = os.environ.get("DISCORD_GUILD_ID")        # optional: sync to one server instantly while testing
        if gid:
            g = discord.Object(int(gid))
            self.tree.copy_global_to(guild=g)
            await self.tree.sync(guild=g)
        else:
            await self.tree.sync()                       # global commands can take a little while to appear


client = Atlas()


async def finish_message(interaction, game, state, headline, color):
    n = len(game["images"])
    files = [image_file(game, i) for i in range(n)]
    e = discord.Embed(title=f"Sphagn-ordle #{game['id']}", description=headline, color=color)
    sec = TAX.section_hint(game["species"])
    e.add_field(name="Answer", value=f"*{game['species']}*" + (f" · section {sec}" if sec else ""), inline=False)
    h = history_text(state)
    if h:
        e.add_field(name="Guesses", value=h, inline=False)
    e.add_field(name="All images", value=" → ".join(i["label"] for i in game["images"]), inline=False)
    await interaction.followup.send(embed=e, files=files)


@client.tree.command(name="sphagnordle", description="Start a Sphagn-ordle round in this channel")
async def start(interaction: discord.Interaction):
    cid = interaction.channel_id
    async with lock_for(cid):
        state = STORE.get_round(cid)
        if state:
            game = GAMES[state["game"]]
            idx = images_shown(state, game) - 1
            await interaction.response.send_message(
                "A round is already running here. Latest image:",
                embed=round_embed(game, state, idx), file=image_file(game, idx))
            return
        gid = STORE.pick_game(scope_of(interaction), list(GAMES))
        game, state = GAMES[gid], new_state(gid)
        STORE.save_round(cid, state)
        await interaction.response.send_message(
            embed=round_embed(game, state, 0,
                              f"New round! You get {MAX_GUESSES} guesses; every wrong guess reveals another image.\nUse `/guess` (start typing a species)."),
            file=image_file(game, 0))


@client.tree.command(name="guess", description="Guess the species")
@app_commands.describe(species="e.g. capillifolium or Sphagnum capillifolium")
async def guess(interaction: discord.Interaction, species: str):
    cid = interaction.channel_id
    async with lock_for(cid):
        state = STORE.get_round(cid)
        if not state:
            await interaction.response.send_message("No round is running in this channel. Start one with `/sphagnordle`.", ephemeral=True)
            return
        game = GAMES[state["game"]]
        sp = normalize_guess(species, TAX, SPECIES_NAMES)
        if not sp:
            await interaction.response.send_message("I don't know that species. Pick one from the list that appears as you type.", ephemeral=True)
            return
        res = apply_guess(state, game, sp, TAX, user=interaction.user.display_name)
        if res["kind"] == "duplicate":
            await interaction.response.send_message(f"{short(sp)} was already guessed.", ephemeral=True)
            return
        if res["over"]:
            STORE.end_round(cid)
        else:
            STORE.save_round(cid, state)
        n = len(state["guesses"])
        if res["kind"] == "right":
            STORE.add_win(scope_of(interaction), interaction.user.id, interaction.user.display_name)
            await interaction.response.send_message(f"🎉 **{interaction.user.display_name}** got it in {n} guess{'' if n == 1 else 'es'}!")
            await finish_message(interaction, game, state, f"🎉 It was **{game['species']}**!", 0x62A653)
        elif res["over"]:
            await interaction.response.send_message(f"Out of guesses. It was **{game['species']}**.")
            await finish_message(interaction, game, state, "Better luck next time!", 0x888888)
        else:
            if res["kind"] == "close":
                headline = f"🟨 Not {short(sp)}, but the **section is right**: {res['section']}."
            else:
                headline = f"Not {short(sp)}." + (f" (That one is in section {res['section']}, not the right section.)" if res["section"] else "")
            idx = res["new_image"]
            await interaction.response.send_message(
                embed=round_embed(game, state, idx, headline + f"\n{MAX_GUESSES - n} guess{'' if MAX_GUESSES - n == 1 else 'es'} left."),
                file=image_file(game, idx))


@guess.autocomplete("species")
async def guess_autocomplete(interaction: discord.Interaction, current: str) -> List[app_commands.Choice[str]]:
    q = current.lower().replace("sphagnum", "").replace("s.", "").strip()
    out = []
    for name in SPECIES_NAMES:
        if q in name.lower().replace("sphagnum", "").strip():
            sec = TAX.section_hint(name)
            out.append(app_commands.Choice(name=(short(name) + (f" ({sec})" if sec else ""))[:100], value=name))
            if len(out) == 25:
                break
    return out


@client.tree.command(name="images", description="Show every image revealed so far in this round")
async def images(interaction: discord.Interaction):
    state = STORE.get_round(interaction.channel_id)
    if not state:
        await interaction.response.send_message("No round is running in this channel.", ephemeral=True)
        return
    game = GAMES[state["game"]]
    n = images_shown(state, game)
    await interaction.response.send_message(f"Images revealed so far ({n}/{len(game['images'])}):", files=[image_file(game, i) for i in range(n)])


@client.tree.command(name="giveup", description="Reveal the answer and end the round")
async def giveup(interaction: discord.Interaction):
    cid = interaction.channel_id
    async with lock_for(cid):
        state = STORE.get_round(cid)
        if not state:
            await interaction.response.send_message("No round is running in this channel.", ephemeral=True)
            return
        game = GAMES[state["game"]]
        state["over"] = True
        STORE.end_round(cid)
        await interaction.response.send_message(f"{interaction.user.display_name} gave up. It was **{game['species']}**.")
        await finish_message(interaction, game, state, "Round ended.", 0x888888)


@client.tree.command(name="leaderboard", description="Most rounds won on this server")
async def leaderboard(interaction: discord.Interaction):
    rows = STORE.top(scope_of(interaction))
    text = "\n".join(f"{i+1}. {n}: {w} win{'' if w == 1 else 's'}" for i, (n, w) in enumerate(rows)) or "No wins yet. Start with `/sphagnordle`!"
    await interaction.response.send_message(embed=discord.Embed(title="🏆 Sphagn-ordle leaderboard", description=text, color=0xE8B931))


@client.event
async def on_ready():
    print(f"Logged in as {client.user} - {len(GAMES)} games loaded")


if __name__ == "__main__":
    client.run(get_token())
