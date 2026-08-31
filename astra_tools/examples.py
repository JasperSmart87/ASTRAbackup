"""Worked example shapes for EXPERIMENT bodies (learn structure; write your own)."""
# Example 1 — flat measure
# import numpy as np
# from astra_tools.fractals import sierpinski, box_count_dimension
# pts = sierpinski(15000, seed=0)
# print(f"box_dim={box_count_dimension(pts):.4f}")

# Example 2 — parameter sweep
# import numpy as np
# from astra_tools.fractals import sierpinski, box_count_dimension
# for n in (2000, 8000, 20000):
#     d = box_count_dimension(sierpinski(n, seed=1))
#     print(f"n={n} dim={d:.4f}")

# Example 3 — topology cluster count
# import numpy as np
# from astra_tools.topology import dominant_b0
# from astra_tools.fractals import sierpinski
# print("clusters", dominant_b0(sierpinski(4000)[:400]))

EXAMPLES = [
    "flat: generate points -> measure one number -> print",
    "sweep: for-loop over a parameter, print trend",
    "compare: two cases, report the difference",
]
