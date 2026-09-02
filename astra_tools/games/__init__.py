"""astra_tools.games -- text games she can choose to play.

Neuro-sama plays games through a typed protocol: the game states itself in
plain text, lists the actions she may take, and a bad pick comes back with
the legal ones. Only games whose whole state fits in text work well. These
three fit: Mastermind (inference from explicit feedback), Sokoban (planning),
Wordle (inference from letters). Stdlib only, deterministic by seed, every
move recorded.
"""
