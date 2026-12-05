import numpy as np
from gudhi import RipsComplex, RipsComplexPersistence

def compute_b0(point_cloud_path: str) -> dict:
    """
    Compute Betti number b0 (connected components) for a point cloud stored in .npy format.
    Uses Gudhi's Rips complex to infer homology.
    """
    points = np.load(point_cloud_path)
    rips_complex = RipsComplex(points=points, max_edge_length=1.0)  # Adjust threshold as needed
    persistence = rips_complex.create_persistence()
    
    # Extract b0 (connected components) from persistence intervals
    b0_intervals = persistence.get_persistence_intervals_for_dimension(0)
    b0_count = len(b0_intervals)
    
    return {
        "path": point_cloud_path,
        "b0": b0_count
    }

# Example usage (not executed here):
# result = compute_b0("sponge_3_σ0.1.npy")