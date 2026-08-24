"""Backfill: give event ba8d8345 its pictures back (2026-08-23 sitting).

A 17-minute cozy-Minecraft sitting was kept with looks=0 because the
vision branch never called note() (fixed in 0fe09df). The 55 pictures
of that evening survived in exactly one place: the run log Jasper
pasted. This puts them into the kept event, timestamped, in order.
Run ONLY while her process is down. Atomic rewrite.
"""
import io
import json
import os
import time

PICTURES = [
    ("21:48:04", "A video player interface showing an animated character and accompanying article text."),
    ("21:48:30", "The scene shows a single figure standing amidst dense, bright green grass under a clear sky."),
    ("21:48:42", "A character stands in a grassy, forested area."),
    ("21:48:57", "A Minecraft character stands in a grassy field with an animal visible to the right."),
    ("21:49:10", "A female character model stands in a lush, blocky jungle environment."),
    ("21:49:25", "A single figure stands in a lush, flower-filled grassy field under a blue sky."),
    ("21:49:41", "A vast Minecraft landscape of green grass and blue sky stretches out before us."),
    ("21:49:54", "A detailed satellite-style map showing a large landmass surrounded by water features."),
    ("21:50:16", "A scenic screenshot of an open-world Minecraft biome under a blue sky."),
    ("21:50:31", "A wooden chest with visible smoke particles sitting in a grassy field."),
    ("21:50:50", "A wide shot of a character standing in a grassy Minecraft biome."),
    ("21:51:06", "A blocky Minecraft landscape featuring grassy ground and surrounding earthen walls."),
    ("21:51:24", "A Minecraft landscape featuring a light gray mob in green grass."),
    ("21:51:43", "A Minecraft scene showing green grass, overgrown bushes, and a single blue flower against a dark background wall."),
    ("21:52:03", "A screenshot of a player standing in a large, green, blocky video game world."),
    ("21:52:22", "We've seen a serene, pastoral scene in a blocky video game world."),
    ("21:52:39", "A screenshot showing a tiered landscape made of dirt and grass blocks in the game Minecraft."),
    ("21:52:57", "The player is interacting with the crafting menu, searching for \"San Franco."),
    ("21:53:13", "A first-person view of a green, forested valley in a video game."),
    ("21:53:29", "A wide view of a grassy, forested Minecraft world."),
    ("21:53:50", "A Minecraft player stands in a grassy area looking toward a cave entrance."),
    ("21:54:09", "The view is focused on a simple, earthen corner inside a Minecraft structure."),
    ("21:54:26", "The image shows a dark, enclosed space with game UI visible."),
    ("21:54:47", "The player is standing in a dense, grassy area with dark structures visible behind the foliage."),
    ("21:55:07", "A first look at a dark cavern with glowing natural light and player characters visible in the distance."),
    ("21:55:27", "Minecraft gameplay showing book breaking and footsteps in a grassy area."),
    ("21:55:42", "A view of a large, suspended purple structure above a flowery Minecraft landscape."),
    ("21:56:00", "A first-person view of a pink-flowered meadow in Minecraft."),
    ("21:56:18", "The view is of a vibrant, flower-dotted Minecraft meadow with structures nestled among the trees."),
    ("21:56:36", "The image shows a grassy Minecraft overworld with two wooden chests and visible inventory details."),
    ("21:56:56", "A first-person view of an underground hallway in Minecraft."),
    ("21:57:13", "The characters are navigating a dimly lit, underground passage filled with hostile elements."),
    ("21:57:31", "A view of a lush, natural-looking underground area in Minecraft."),
    ("21:57:49", "A Minecraft overworld view showing scattered wood resources and grass blocks."),
    ("21:58:08", "A first-person view of a grassy Minecraft landscape with flowers and distant hills."),
    ("21:58:24", "A wide view of a blocky, sunny landscape with tall grass."),
    ("21:58:44", "The player is standing in a lush, blocky forest clearing filled with small white and pink flowers."),
    ("21:59:02", "A view of a lush, blocky Minecraft forest clearing."),
    ("21:59:23", "A complex game menu is displayed over a green, forested landscape."),
    ("21:59:42", "A first-person view of a grassy area with wooden structures."),
    ("22:00:06", "A player character stands near a small campfire surrounded by dirt structures."),
    ("22:00:22", "A peaceful Minecraft landscape with flowering trees and green grass."),
    ("22:00:40", "We are looking out over an expansive, sunlit plain in a video game."),
    ("22:01:00", "A vast, golden-lit Minecraft landscape overlooks a deep valley."),
    ("22:01:19", "We are looking at a first-person view of a forest edge in Minecraft."),
    ("22:01:35", "A blocky forest landscape with visible UI elements in the corner."),
    ("22:01:51", "The scene shows a newly established camp with basic survival amenities."),
    ("22:02:08", "A screenshot of a video game's crafting and inventory menu showing various items and a search bar."),
    ("22:02:27", "A screenshot of a survival-style video game set in a grassy outdoor area at night."),
    ("22:02:46", "We are standing in a flower-filled Minecraft clearing with mysterious pillars nearby."),
    ("22:03:04", "The scene captures a character facing away from the viewer in a grassy field filled with vibrant pink flowers."),
    ("22:03:23", "The player stands on a grassy bluff overlooking a vast valley filled with pink flowers and dark forests."),
    ("22:03:43", "A screenshot of the game world from the player's perspective."),
    ("22:04:03", "A screenshot of a grassy, flower-filled Minecraft world at night with a visible path and UI elements."),
    ("22:04:19", "A grassy area filled with pink blossoms and two player characters exploring."),
]


def _epoch(hms: str) -> float:
    t = time.strptime("2026-08-23 " + hms, "%Y-%m-%d %H:%M:%S")
    return float(time.mktime(t))


def main() -> None:
    path = "watch_events.jsonl"
    rows = [ln for ln in io.open(path, encoding="utf-8-sig") if ln.strip()]
    last = json.loads(rows[-1])
    ev_id = str(last.get("id") or "")
    assert ev_id.startswith("ba8d8345"), "last event is not ba8d8345: " + ev_id[:8]
    assert not (last.get("looks") or []), "event already has looks; refusing"
    last["looks"] = [
        {"at": _epoch(hms), "text": text} for hms, text in PICTURES
    ]
    last["n_looks"] = len(last["looks"])
    rows[-1] = json.dumps(last, ensure_ascii=False) + "\n"
    tmp = path + ".tmp_backfill"
    with io.open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.writelines(rows)
    os.replace(tmp, path)
    print("backfilled", ev_id[:8], "n_looks=", last["n_looks"])


if __name__ == "__main__":
    main()
