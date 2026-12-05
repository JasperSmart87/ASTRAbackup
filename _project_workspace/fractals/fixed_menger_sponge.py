def menger_sponge(order: int = 3, n_points: int = 0) -> np.ndarray:
    """
    Generate Menger sponge points for box-counting tests.
    
    Fixes for the archived version (2026-10-17):
    - Keeps 20/27 sub-cubes per level (not 26), scaling each by 1/3
    - Uses `n_points` to cap subsampling
    - Supports noise injection at order 0.
    """
    order = max(0, int(order))
    if order == 0:
        # Seed for noise (e.g., via a random offset)
        return np.random.rand(8) * 2 - 1  # Uniform in [-1,1] cube
    
    def recurse(levels_left: int = order) -> list[np.ndarray]:
        if levels_left == 0:
            return [
                np.array([x / 3.0 + i/3.0 for i in range(3)], dtype=float)
                for x in [[1, 1], [1, 2], [1, 0], 
                          [2, 1], [2, 2], [2, 0],
                          [0, 1]] + [[j] * 3 for j in [1, 2, 0]]
            ]
        
        cubes = recurse(levels_left - 1)
        # Exclude centre and face centres (6 of the original 9)
        cubes = [cube for cube in cubes
                if not all(cube[0] == 1 and cube[1] == 1) 
                   and all((cube[0], cube[1]) not in [(x, y) for x,y in [(1,1),(2,1),(1,2),(2,2),(0,1),(0,2)]])
               ]
        # Scale by 1/3 and adjust to centre
        return [
            cube / 3.0 + np.array([1/6, 1/6, 1/6]) for cube in cubes
        ]
    
    pts = recurse()
    # Apply subsampling cap if specified
    if n_points > 0:
        target = min(n_points, len(pts))
        return np.random.choice(pts, size=target, replace=False)
    return np.vstack(pts)
