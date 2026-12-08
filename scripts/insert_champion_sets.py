"""Insert competitive sets for Champions PE Pokémon that lack one."""
import sqlite3, json
from pathlib import Path

DB = Path(__file__).resolve().parent.parent / "pokedex.db"
FMT = "Champions PE"

# (name, set_name, ability, item, nature, evs, moves)
# item / ability can be a list for options shown in the UI
SETS = [
    # ── Gen I ──────────────────────────────────────────────
    ("arbok", "Intimidate Support",
     "Intimidate", ["Black Sludge", "Rocky Helmet"], "Impish",
     {"hp": 252, "def": 128, "spd": 128},
     ["Glare", "Coil", "Gunk Shot", "Protect"]),

    ("pikachu", "Light Ball Attacker",
     "Lightning Rod", "Light Ball", "Hasty",
     {"atk": 252, "spa": 4, "spe": 252},
     ["Fake Out", "Volt Tackle", "Grass Knot", "Protect"]),

    ("raichu", "Electric Attacker",
     "Lightning Rod", "Life Orb", "Timid",
     {"spa": 252, "hp": 4, "spe": 252},
     ["Thunderbolt", "Grass Knot", "Focus Blast", "Protect"]),

    ("raichu-alola", "Surge Surfer",
     "Surge Surfer", "Life Orb", "Timid",
     {"spa": 252, "hp": 4, "spe": 252},
     ["Psychic", "Thunderbolt", "Grass Knot", "Protect"]),

    ("clefable", "Magic Guard Support",
     "Magic Guard", ["Sitrus Berry", "Life Orb"], "Calm",
     {"hp": 252, "def": 100, "spd": 156},
     ["Moonblast", "Follow Me", "Helping Hand", "Protect"]),

    ("ninetales", "Drought Setter",
     "Drought", ["Heat Rock", "Sitrus Berry"], "Timid",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Heat Wave", "Flamethrower", "Will-O-Wisp", "Protect"]),

    ("vileplume", "Chlorophyll Sun Abuser",
     "Chlorophyll", "Life Orb", "Modest",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Petal Blizzard", "Sludge Bomb", "Sleep Powder", "Protect"]),

    ("alakazam", "Magic Guard Attacker",
     "Magic Guard", "Life Orb", "Timid",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Psychic", "Shadow Ball", "Focus Blast", "Protect"]),

    ("machamp", "No Guard Guts",
     "No Guard", ["Assault Vest", "Flame Orb"], "Adamant",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Dynamic Punch", "Rock Slide", "Ice Punch", "Knock Off"]),

    ("victreebel", "Chlorophyll Attacker",
     "Chlorophyll", "Life Orb", "Modest",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Solar Beam", "Sludge Bomb", "Weather Ball", "Protect"]),

    ("slowbro", "Regenerator Support",
     "Regenerator", "Sitrus Berry", "Bold",
     {"hp": 252, "def": 252, "spd": 4},
     ["Scald", "Ice Beam", "Slack Off", "Trick Room"]),

    ("slowbro-galar", "Assault Vest Attacker",
     "Regenerator", "Assault Vest", "Modest",
     {"hp": 252, "spa": 172, "spd": 84},
     ["Psyshock", "Flamethrower", "Ice Beam", "Surf"]),

    ("gengar", "Cursed Body Attacker",
     "Cursed Body", ["Life Orb", "Choice Specs"], "Timid",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Shadow Ball", "Sludge Wave", "Focus Blast", "Protect"]),

    ("starmie", "Natural Cure Attacker",
     "Natural Cure", "Life Orb", "Timid",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Scald", "Ice Beam", "Thunderbolt", "Protect"]),

    ("pinsir", "Mold Breaker Attacker",
     "Mold Breaker", "Life Orb", "Jolly",
     {"hp": 4, "atk": 252, "spe": 252},
     ["X-Scissor", "Close Combat", "Rock Slide", "Protect"]),

    ("tauros", "Intimidate Attacker",
     "Intimidate", "Choice Band", "Jolly",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Double-Edge", "Rock Slide", "Earthquake", "Iron Head"]),

    ("tauros-paldea-combat-breed", "Combat Breed",
     "Intimidate", "Choice Band", "Jolly",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Close Combat", "Rock Slide", "Low Kick", "Zen Headbutt"]),

    ("tauros-paldea-blaze-breed", "Blaze Breed",
     "Intimidate", "Life Orb", "Jolly",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Flare Blitz", "Close Combat", "Rock Slide", "Protect"]),

    ("tauros-paldea-aqua-breed", "Aqua Breed",
     "Intimidate", "Life Orb", "Jolly",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Wave Crash", "Close Combat", "Rock Slide", "Protect"]),

    ("jolteon", "Volt Absorb Attacker",
     "Volt Absorb", "Choice Specs", "Timid",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Thunderbolt", "Shadow Ball", "Hyper Voice", "Volt Switch"]),

    ("flareon", "Flash Fire Attacker",
     "Flash Fire", "Choice Band", "Adamant",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Flare Blitz", "Double-Edge", "Quick Attack", "Superpower"]),

    ("vaporeon", "Water Absorb Support",
     "Water Absorb", "Sitrus Berry", "Bold",
     {"hp": 252, "def": 204, "spd": 52},
     ["Scald", "Helping Hand", "Icy Wind", "Protect"]),

    ("dragonite", "Multiscale Attacker",
     "Multiscale", ["Lum Berry", "Choice Band"], "Adamant",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Extreme Speed", "Dragon Claw", "Fire Punch", "Protect"]),

    # ── Gen II ──────────────────────────────────────────────
    ("meganium", "Flower Veil Support",
     "Leaf Guard", "Sitrus Berry", "Bold",
     {"hp": 252, "def": 168, "spd": 88},
     ["Petal Dance", "Leech Seed", "Aromatherapy", "Protect"]),

    ("typhlosion", "Blaze Attacker",
     "Flash Fire", ["Choice Specs", "Life Orb"], "Timid",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Heat Wave", "Focus Blast", "Eruption", "Protect"]),

    ("feraligatr", "Sheer Force Attacker",
     "Sheer Force", "Life Orb", "Jolly",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Waterfall", "Ice Punch", "Crunch", "Protect"]),

    ("ariados", "Swarm Attacker",
     "Swarm", ["Black Sludge", "Life Orb"], "Adamant",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Leech Life", "Sticky Web", "Toxic", "Protect"]),

    ("ampharos", "Plus Attacker",
     "Static", ["Assault Vest", "Choice Specs"], "Modest",
     {"hp": 252, "spa": 172, "spd": 84},
     ["Thunderbolt", "Dragon Pulse", "Focus Blast", "Volt Switch"]),

    ("politoed", "Drizzle Setter",
     "Drizzle", ["Sitrus Berry", "Damp Rock"], "Modest",
     {"hp": 252, "spa": 80, "spd": 176},
     ["Scald", "Ice Beam", "Helping Hand", "Protect"]),

    ("espeon", "Magic Bounce Setter",
     "Magic Bounce", ["Life Orb", "Sitrus Berry"], "Timid",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Psychic", "Shadow Ball", "Dazzling Gleam", "Protect"]),

    ("umbreon", "Synchronize Wall",
     "Synchronize", "Sitrus Berry", "Calm",
     {"hp": 252, "def": 88, "spd": 168},
     ["Foul Play", "Helping Hand", "Yawn", "Protect"]),

    ("slowking", "Regenerator Support",
     "Regenerator", "Sitrus Berry", "Calm",
     {"hp": 252, "def": 100, "spd": 156},
     ["Scald", "Ice Beam", "Trick Room", "Protect"]),

    ("forretress", "Sturdy Support",
     "Sturdy", "Sitrus Berry", "Relaxed",
     {"hp": 252, "def": 252, "spd": 4},
     ["Volt Switch", "Gyro Ball", "Spiky Shield", "Protect"]),

    ("steelix", "Sheer Force Wall",
     "Sheer Force", ["Sitrus Berry", "Assault Vest"], "Impish",
     {"hp": 252, "def": 176, "spd": 80},
     ["Iron Head", "Earthquake", "Rock Slide", "Protect"]),

    ("qwilfish", "Intimidate Support",
     "Intimidate", ["Rocky Helmet", "Black Sludge"], "Impish",
     {"hp": 252, "def": 168, "spd": 88},
     ["Waterfall", "Poison Jab", "Haze", "Protect"]),

    ("heracross", "Guts Attacker",
     "Guts", "Flame Orb", "Adamant",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Close Combat", "Megahorn", "Rock Blast", "Protect"]),

    ("skarmory", "Sturdy Support",
     "Sturdy", ["Sitrus Berry", "Rocky Helmet"], "Impish",
     {"hp": 252, "def": 176, "spd": 80},
     ["Brave Bird", "Iron Head", "Whirlwind", "Protect"]),

    ("houndoom", "Flash Fire Attacker",
     "Flash Fire", ["Life Orb", "Choice Specs"], "Timid",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Heat Wave", "Dark Pulse", "Sludge Bomb", "Protect"]),

    # ── Gen III ─────────────────────────────────────────────
    ("sceptile", "Unburden Attacker",
     "Unburden", ["Life Orb", "Focus Sash"], "Timid",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Leaf Storm", "Dragon Pulse", "Focus Blast", "Protect"]),

    ("blaziken", "Speed Boost Attacker",
     "Speed Boost", ["Life Orb", "Focus Sash"], "Adamant",
     {"hp": 4, "atk": 252, "spe": 252},
     ["High Jump Kick", "Flare Blitz", "Rock Slide", "Protect"]),

    ("swampert", "Torrent Attacker",
     "Torrent", ["Life Orb", "Assault Vest"], "Adamant",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Waterfall", "Earthquake", "Ice Punch", "Protect"]),

    ("gardevoir", "Telepathy Attacker",
     "Telepathy", ["Choice Specs", "Sitrus Berry"], "Modest",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Moonblast", "Psychic", "Shadow Ball", "Protect"]),

    ("sableye", "Prankster Support",
     "Prankster", "Sitrus Berry", "Bold",
     {"hp": 252, "def": 168, "spd": 88},
     ["Will-O-Wisp", "Quash", "Fake Out", "Recover"]),

    ("mawile", "Intimidate Attacker",
     "Intimidate", ["Life Orb", "Focus Sash"], "Adamant",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Play Rough", "Iron Head", "Sucker Punch", "Protect"]),

    ("aggron", "Rock Head Attacker",
     "Rock Head", ["Assault Vest", "Sitrus Berry"], "Adamant",
     {"hp": 252, "atk": 172, "spe": 84},
     ["Head Smash", "Iron Head", "Heavy Slam", "Protect"]),

    ("medicham", "Pure Power Attacker",
     "Pure Power", ["Life Orb", "Focus Sash"], "Jolly",
     {"hp": 4, "atk": 252, "spe": 252},
     ["High Jump Kick", "Zen Headbutt", "Ice Punch", "Protect"]),

    ("manectric", "Lightning Rod Setter",
     "Lightning Rod", ["Manectite", "Choice Specs"], "Timid",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Thunderbolt", "Overheat", "Volt Switch", "Protect"]),

    ("sharpedo", "Speed Boost Attacker",
     "Speed Boost", ["Life Orb", "Focus Sash"], "Adamant",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Waterfall", "Crunch", "Ice Fang", "Protect"]),

    ("camerupt", "Sheer Force Trick Room",
     "Solid Rock", ["Choice Specs", "Assault Vest"], "Quiet",
     {"hp": 252, "spa": 252, "spe": 4},
     ["Heat Wave", "Earth Power", "Ancient Power", "Protect"]),

    ("torkoal", "Drought Trick Room",
     "Drought", "Heat Rock", "Quiet",
     {"hp": 252, "spa": 252, "spe": 4},
     ["Heat Wave", "Earth Power", "Eruption", "Protect"]),

    ("altaria", "Cloud Nine Support",
     "Natural Cure", ["Sitrus Berry", "Altarianite"], "Careful",
     {"hp": 252, "def": 120, "spd": 136},
     ["Dragon Dance", "Return", "Hyper Voice", "Protect"]),

    ("milotic", "Marvel Scale Support",
     "Marvel Scale", ["Sitrus Berry", "Assault Vest"], "Bold",
     {"hp": 252, "def": 148, "spd": 108},
     ["Scald", "Ice Beam", "Helping Hand", "Protect"]),

    ("castform", "Forecast Attacker",
     "Forecast", "Life Orb", "Timid",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Weather Ball", "Hurricane", "Thunder", "Protect"]),

    ("banette", "Prankster Support",
     "Prankster", ["Sitrus Berry", "Life Orb"], "Adamant",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Shadow Sneak", "Play Rough", "Will-O-Wisp", "Protect"]),

    ("chimecho", "Levitate Support",
     "Levitate", "Sitrus Berry", "Calm",
     {"hp": 252, "def": 100, "spd": 156},
     ["Helping Hand", "Heal Bell", "Psyshock", "Protect"]),

    ("absol", "Super Luck Attacker",
     "Super Luck", ["Life Orb", "Lum Berry"], "Adamant",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Night Slash", "Sucker Punch", "Play Rough", "Protect"]),

    ("glalie", "Moody Attacker",
     "Inner Focus", "Focus Sash", "Hasty",
     {"hp": 4, "atk": 128, "spe": 252},
     ["Freeze-Dry", "Explosion", "Ice Shard", "Protect"]),

    ("metagross", "Clear Body Attacker",
     "Clear Body", ["Lum Berry", "Assault Vest"], "Adamant",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Meteor Mash", "Zen Headbutt", "Ice Punch", "Protect"]),

    # ── Gen IV ──────────────────────────────────────────────
    ("torterra", "Shellarmor Attacker",
     "Shell Armor", "Assault Vest", "Adamant",
     {"hp": 252, "atk": 172, "spd": 84},
     ["Wood Hammer", "Earthquake", "Rock Slide", "Crunch"]),

    ("infernape", "Iron Fist Attacker",
     "Iron Fist", "Life Orb", "Jolly",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Close Combat", "Flare Blitz", "Thunder Punch", "Fake Out"]),

    ("empoleon", "Defiant Attacker",
     "Defiant", "Assault Vest", "Modest",
     {"hp": 252, "spa": 172, "spd": 84},
     ["Scald", "Flash Cannon", "Ice Beam", "Grass Knot"]),

    ("staraptor", "Reckless Attacker",
     "Reckless", ["Choice Band", "Life Orb"], "Jolly",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Brave Bird", "Double-Edge", "Close Combat", "Quick Attack"]),

    ("luxray", "Intimidate Attacker",
     "Intimidate", "Choice Band", "Adamant",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Wild Charge", "Crunch", "Ice Fang", "Superpower"]),

    ("roserade", "Technician Attacker",
     "Natural Cure", ["Life Orb", "Choice Specs"], "Timid",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Sludge Bomb", "Dazzling Gleam", "Energy Ball", "Protect"]),

    ("rampardos", "Sheer Force Attacker",
     "Sheer Force", "Choice Band", "Jolly",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Head Smash", "Earthquake", "Ice Punch", "Zen Headbutt"]),

    ("bastiodon", "Sturdy Wall",
     "Sturdy", "Sitrus Berry", "Careful",
     {"hp": 252, "def": 128, "spd": 128},
     ["Iron Head", "Rock Slide", "Wide Guard", "Protect"]),

    ("lopunny", "Klutz Attacker",
     "Limber", ["Choice Band", "Life Orb"], "Jolly",
     {"hp": 4, "atk": 252, "spe": 252},
     ["High Jump Kick", "Return", "Ice Punch", "Fake Out"]),

    ("spiritomb", "Pressure Wall",
     "Pressure", "Assault Vest", "Careful",
     {"hp": 252, "def": 84, "spd": 172},
     ["Foul Play", "Sucker Punch", "Shadow Sneak", "Will-O-Wisp"]),

    ("lucario", "Steadfast Attacker",
     "Inner Focus", "Life Orb", "Timid",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Aura Sphere", "Flash Cannon", "Shadow Ball", "Protect"]),

    ("hippowdon", "Sand Stream Setter",
     "Sand Stream", "Sitrus Berry", "Impish",
     {"hp": 252, "def": 168, "spd": 88},
     ["Earthquake", "Rock Slide", "Whirlwind", "Protect"]),

    ("toxicroak", "Dry Skin Attacker",
     "Dry Skin", "Life Orb", "Adamant",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Gunk Shot", "Close Combat", "Sucker Punch", "Protect"]),

    ("abomasnow", "Snow Warning Attacker",
     "Snow Warning", ["Sitrus Berry", "Focus Sash"], "Modest",
     {"hp": 252, "spa": 132, "spe": 124},
     ["Blizzard", "Energy Ball", "Ice Shard", "Protect"]),

    ("rhyperior", "Solid Rock Attacker",
     "Solid Rock", ["Assault Vest", "Sitrus Berry"], "Adamant",
     {"hp": 252, "atk": 172, "spd": 84},
     ["Rock Slide", "Earthquake", "Ice Punch", "Megahorn"]),

    ("leafeon", "Chlorophyll Attacker",
     "Chlorophyll", "Life Orb", "Jolly",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Leaf Blade", "X-Scissor", "Return", "Protect"]),

    ("glaceon", "Ice Body Attacker",
     "Ice Body", "Choice Specs", "Modest",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Blizzard", "Shadow Ball", "Water Pulse", "Ice Beam"]),

    ("gliscor", "Poison Heal Support",
     "Poison Heal", "Toxic Orb", "Jolly",
     {"hp": 252, "atk": 104, "spe": 152},
     ["Earthquake", "Knock Off", "U-turn", "Protect"]),

    ("gallade", "Justified Attacker",
     "Justified", ["Life Orb", "Lum Berry"], "Jolly",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Close Combat", "Zen Headbutt", "Ice Punch", "Protect"]),

    ("froslass", "Cursed Body Support",
     "Cursed Body", "Focus Sash", "Timid",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Blizzard", "Shadow Ball", "Icy Wind", "Protect"]),

    # ── Gen V ───────────────────────────────────────────────
    ("serperior", "Contrary Sweeper",
     "Contrary", ["Life Orb", "Choice Specs"], "Timid",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Leaf Storm", "Dragon Pulse", "Giga Drain", "Protect"]),

    ("emboar", "Reckless Attacker",
     "Reckless", ["Life Orb", "Assault Vest"], "Adamant",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Flare Blitz", "High Jump Kick", "Wild Charge", "Protect"]),

    ("samurott", "Sheer Force Attacker",
     "Sheer Force", "Life Orb", "Adamant",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Waterfall", "Megahorn", "Ice Beam", "Protect"]),

    ("watchog", "Analytic Attacker",
     "Analytic", "Focus Sash", "Jolly",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Crunch", "Low Sweep", "Confuse Ray", "Protect"]),

    ("liepard", "Prankster Support",
     "Prankster", "Focus Sash", "Timid",
     {"hp": 4, "spa": 4, "spe": 252},
     ["Fake Out", "Encore", "Thunder Wave", "Protect"]),

    ("simisage", "Gluttony Attacker",
     "Gluttony", "Life Orb", "Timid",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Leaf Storm", "Focus Blast", "Grass Knot", "Protect"]),

    ("simisear", "Gluttony Attacker",
     "Gluttony", "Life Orb", "Timid",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Heat Wave", "Focus Blast", "Grass Knot", "Protect"]),

    ("simipour", "Gluttony Attacker",
     "Gluttony", "Life Orb", "Timid",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Scald", "Ice Beam", "Focus Blast", "Protect"]),

    ("musharna", "Synchronize TR Setter",
     "Synchronize", "Sitrus Berry", "Quiet",
     {"hp": 252, "spa": 196, "spd": 60},
     ["Psychic", "Moonblast", "Trick Room", "Protect"]),

    ("audino", "Regenerator Support",
     "Regenerator", "Sitrus Berry", "Bold",
     {"hp": 252, "def": 168, "spd": 88},
     ["Moonblast", "Heal Bell", "Helping Hand", "Protect"]),

    ("conkeldurr", "Guts Attacker",
     "Guts", "Flame Orb", "Adamant",
     {"hp": 252, "atk": 172, "spd": 84},
     ["Drain Punch", "Mach Punch", "Ice Punch", "Protect"]),

    ("scolipede", "Speed Boost Setter",
     "Speed Boost", "Focus Sash", "Jolly",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Poison Jab", "Rock Slide", "Protect", "Spiky Shield"]),

    ("krookodile", "Intimidate Attacker",
     "Intimidate", ["Choice Scarf", "Life Orb"], "Jolly",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Earthquake", "Crunch", "Rock Slide", "Protect"]),

    ("scrafty", "Intimidate TR Attacker",
     "Intimidate", "Assault Vest", "Adamant",
     {"hp": 252, "atk": 84, "spd": 172},
     ["Drain Punch", "Knock Off", "Ice Punch", "Fake Out"]),

    ("cofagrigus", "Mummy Support",
     "Mummy", "Sitrus Berry", "Bold",
     {"hp": 252, "def": 168, "spd": 88},
     ["Shadow Ball", "Will-O-Wisp", "Trick Room", "Protect"]),

    ("garbodor", "Aftermath Disruptor",
     "Aftermath", "Rocky Helmet", "Impish",
     {"hp": 252, "def": 148, "spd": 108},
     ["Gunk Shot", "Drain Punch", "Toxic Spikes", "Protect"]),

    ("zoroark", "Illusion Attacker",
     "Illusion", ["Life Orb", "Choice Specs"], "Timid",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Dark Pulse", "Focus Blast", "Flamethrower", "Protect"]),

    ("zoroark-hisui", "Illusion Hisui Attacker",
     "Illusion", ["Life Orb", "Choice Specs"], "Timid",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Shadow Ball", "Focus Blast", "Flamethrower", "Protect"]),

    ("reuniclus", "Magic Guard TR Attacker",
     "Magic Guard", "Life Orb", "Quiet",
     {"hp": 252, "def": 56, "spa": 200},
     ["Psychic", "Shadow Ball", "Focus Blast", "Trick Room"]),

    ("vanilluxe", "Snow Warning Attacker",
     "Snow Warning", ["Choice Specs", "Life Orb"], "Modest",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Blizzard", "Freeze-Dry", "Flash Cannon", "Protect"]),

    ("emolga", "Motor Drive Support",
     "Motor Drive", "Focus Sash", "Timid",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Thunderbolt", "Acrobatics", "Encore", "Protect"]),

    ("eelektross", "Levitate Attacker",
     "Levitate", "Assault Vest", "Adamant",
     {"hp": 252, "atk": 172, "spd": 84},
     ["Wild Charge", "Drain Punch", "Crunch", "Thunder Punch"]),

    ("chandelure", "Flash Fire Attacker",
     "Flash Fire", ["Choice Specs", "Life Orb"], "Modest",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Heat Wave", "Shadow Ball", "Energy Ball", "Protect"]),

    ("beartic", "Slush Rush Attacker",
     "Slush Rush", "Choice Band", "Adamant",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Icicle Crash", "Superpower", "Aqua Jet", "Liquidation"]),

    ("stunfisk", "Static Wall",
     "Static", "Sitrus Berry", "Calm",
     {"hp": 252, "def": 80, "spd": 176},
     ["Thunderbolt", "Earth Power", "Scald", "Protect"]),

    ("stunfisk-galar", "Mimicry Trapper",
     "Mimicry", "Rocky Helmet", "Impish",
     {"hp": 252, "def": 148, "spd": 108},
     ["Snap Trap", "Rock Slide", "Earthquake", "Protect"]),

    ("golurk", "Iron Fist Attacker",
     "Iron Fist", ["Choice Band", "Assault Vest"], "Adamant",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Shadow Punch", "Earthquake", "Ice Punch", "Thunder Punch"]),

    # ── Gen VI ──────────────────────────────────────────────
    ("chesnaught", "Bulletproof Support",
     "Bulletproof", "Sitrus Berry", "Impish",
     {"hp": 252, "def": 168, "spd": 88},
     ["Drain Punch", "Wood Hammer", "Spiky Shield", "Protect"]),

    ("delphox", "Blaze Attacker",
     "Blaze", ["Life Orb", "Choice Specs"], "Timid",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Heat Wave", "Psyshock", "Dazzling Gleam", "Protect"]),

    ("greninja", "Protean Attacker",
     "Protean", ["Life Orb", "Choice Specs"], "Timid",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Water Shuriken", "Dark Pulse", "Ice Beam", "Protect"]),

    ("diggersby", "Huge Power Attacker",
     "Huge Power", ["Life Orb", "Choice Band"], "Adamant",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Quick Attack", "Earthquake", "U-turn", "Protect"]),

    ("pyroar", "Unnerve Attacker",
     "Unnerve", ["Choice Specs", "Life Orb"], "Timid",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Heat Wave", "Dark Pulse", "Hyper Voice", "Protect"]),

    ("floette", "Flower Veil Support",
     "Flower Veil", "Eviolite", "Calm",
     {"hp": 252, "def": 132, "spd": 124},
     ["Moonblast", "Aromatherapy", "Helping Hand", "Protect"]),

    ("florges", "Flower Veil Support",
     "Flower Veil", "Sitrus Berry", "Calm",
     {"hp": 252, "def": 88, "spd": 168},
     ["Moonblast", "Aromatherapy", "Helping Hand", "Protect"]),

    ("pangoro", "Iron Fist Attacker",
     "Iron Fist", ["Choice Band", "Assault Vest"], "Adamant",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Hammer Arm", "Crunch", "Ice Punch", "Protect"]),

    ("furfrou", "Fur Coat Support",
     "Fur Coat", "Sitrus Berry", "Impish",
     {"hp": 252, "def": 168, "spd": 88},
     ["Return", "Fake Out", "Thunder Wave", "Protect"]),

    ("meowstic", "Prankster Support",
     "Prankster", "Sitrus Berry", "Timid",
     {"hp": 252, "def": 76, "spd": 180},
     ["Psybeam", "Thunder Wave", "Helping Hand", "Protect"]),

    ("aegislash", "Stance Change Attacker",
     "Stance Change", ["Weakness Policy", "Life Orb"], "Brave",
     {"hp": 252, "atk": 252, "spd": 4},
     ["Shadow Sneak", "Sacred Sword", "Iron Head", "King's Shield"]),

    ("aromatisse", "Aroma Veil Support",
     "Aroma Veil", "Sitrus Berry", "Sassy",
     {"hp": 252, "def": 120, "spd": 136},
     ["Moonblast", "Trick Room", "Aromatherapy", "Protect"]),

    ("slurpuff", "Unburden Sweeper",
     "Unburden", "Sitrus Berry", "Jolly",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Play Rough", "Drain Punch", "Cotton Guard", "Protect"]),

    ("malamar", "Contrary Sweeper",
     "Contrary", ["Assault Vest", "Lum Berry"], "Adamant",
     {"hp": 252, "atk": 172, "spd": 84},
     ["Superpower", "Knock Off", "Psycho Cut", "Protect"]),

    ("barbaracle", "Tough Claws Attacker",
     "Tough Claws", ["White Herb", "Lum Berry"], "Jolly",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Shell Smash", "Razor Shell", "Cross Chop", "Protect"]),

    ("dragalge", "Adaptability Attacker",
     "Adaptability", ["Choice Specs", "Assault Vest"], "Modest",
     {"hp": 252, "spa": 172, "spd": 84},
     ["Draco Meteor", "Sludge Wave", "Scald", "Protect"]),

    ("clawitzer", "Mega Launcher Attacker",
     "Mega Launcher", "Choice Specs", "Modest",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Water Pulse", "Aura Sphere", "Dark Pulse", "Dragon Pulse"]),

    ("heliolisk", "Dry Skin Attacker",
     "Dry Skin", ["Life Orb", "Choice Specs"], "Timid",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Thunderbolt", "Hyper Voice", "Surf", "Protect"]),

    ("tyrantrum", "Rock Head Attacker",
     "Rock Head", "Choice Band", "Jolly",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Head Smash", "Dragon Claw", "Earthquake", "Ice Fang"]),

    ("aurorus", "Snow Warning Attacker",
     "Snow Warning", ["Choice Specs", "Assault Vest"], "Modest",
     {"hp": 252, "spa": 172, "spd": 84},
     ["Blizzard", "Earth Power", "Freeze-Dry", "Protect"]),

    ("hawlucha", "Unburden Sweeper",
     "Unburden", "Power Herb", "Jolly",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Sky Attack", "High Jump Kick", "Acrobatics", "Protect"]),

    ("dedenne", "Cheek Pouch Support",
     "Cheek Pouch", "Sitrus Berry", "Timid",
     {"hp": 252, "spa": 4, "spe": 252},
     ["Thunderbolt", "Nuzzle", "Helping Hand", "Protect"]),

    ("goodra", "Sap Sipper Attacker",
     "Sap Sipper", "Assault Vest", "Modest",
     {"hp": 252, "spa": 172, "spd": 84},
     ["Draco Meteor", "Sludge Bomb", "Ice Beam", "Fire Blast"]),

    ("klefki", "Prankster Support",
     "Prankster", "Light Clay", "Calm",
     {"hp": 252, "def": 76, "spd": 180},
     ["Reflect", "Light Screen", "Thunder Wave", "Protect"]),

    ("trevenant", "Harvest Support",
     "Harvest", "Sitrus Berry", "Careful",
     {"hp": 252, "def": 56, "spd": 200},
     ["Phantom Force", "Wood Hammer", "Leech Seed", "Protect"]),

    ("gourgeist", "Frisk Support",
     "Frisk", "Sitrus Berry", "Careful",
     {"hp": 252, "def": 120, "spd": 136},
     ["Shadow Sneak", "Will-O-Wisp", "Synthesis", "Protect"]),

    ("avalugg", "Sturdy Wall",
     "Sturdy", "Sitrus Berry", "Impish",
     {"hp": 252, "def": 176, "spd": 80},
     ["Avalanche", "Body Press", "Wide Guard", "Protect"]),

    ("avalugg-hisui", "Solid Rock Wall",
     "Solid Rock", "Sitrus Berry", "Impish",
     {"hp": 252, "def": 176, "spd": 80},
     ["Avalanche", "Earthquake", "Body Press", "Protect"]),

    # ── Gen VII+ ────────────────────────────────────────────
    ("crabominable", "Iron Fist TR Attacker",
     "Iron Fist", "Choice Band", "Adamant",
     {"hp": 4, "atk": 252, "spe": 252},
     ["Ice Hammer", "Close Combat", "Ice Punch", "Earthquake"]),

    # ── Gen VIII+ ───────────────────────────────────────────
    ("falinks", "Battle Armor Attacker",
     "Battle Armor", "Choice Band", "Jolly",
     {"hp": 4, "atk": 252, "spe": 252},
     ["No Retreat", "Close Combat", "Megahorn", "Throat Chop"]),

    # ── Gen IX+ ─────────────────────────────────────────────
    ("scovillain", "Chlorophyll Attacker",
     "Chlorophyll", "Choice Specs", "Timid",
     {"hp": 4, "spa": 252, "spe": 252},
     ["Leaf Storm", "Overheat", "Energy Ball", "Protect"]),
]


def main():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row

    inserted = 0
    skipped  = 0
    not_found = []

    for entry in SETS:
        name, set_name, ability, item, nature, evs, moves = entry
        row = conn.execute("SELECT id FROM pokemon WHERE name = ?", (name,)).fetchone()
        if not row:
            not_found.append(name)
            continue
        pid = row["id"]
        # Skip if a Champions PE set already exists for this Pokémon
        existing = conn.execute(
            "SELECT id FROM competitive_sets WHERE pokemon_id=? AND format=?",
            (pid, FMT)
        ).fetchone()
        if existing:
            skipped += 1
            continue
        conn.execute(
            """INSERT INTO competitive_sets
               (pokemon_id, format, set_name, ability, item, nature, evs, ivs, moves)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                pid, FMT, set_name,
                json.dumps(ability) if ability else None,
                json.dumps(item),
                json.dumps(nature),
                json.dumps(evs),
                json.dumps({}),
                json.dumps(moves),
            ),
        )
        inserted += 1

    conn.commit()
    conn.close()

    print(f"Inserted : {inserted}")
    print(f"Skipped  : {skipped} (already had Champions PE set)")
    if not_found:
        print(f"Not found: {not_found}")


if __name__ == "__main__":
    main()
