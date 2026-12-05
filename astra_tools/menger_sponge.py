import numpy as np
from scipy.stats import norm

def simulate_returns(mean=0.05, std_dev=0.2, n_simulations=1000):
    """
    Simulate daily returns for a financial asset with given mean and standard deviation.

    Parameters:
        mean (float): Expected daily return.
        std_dev (float): Standard deviation of daily returns.
        n_simulations (int): Number of simulations to run.

    Returns:
        np.ndarray: Array of simulated daily returns.
    """
    # Generate random normal distribution
    returns = np.random.normal(loc=mean, scale=std_dev, size=n_simulations)
    return returns

def calculate_cumulative_returns(returns):
    """
    Calculate cumulative returns from a series of daily returns.

    Parameters:
        returns (np.ndarray): Array of daily returns.

    Returns:
        np.ndarray: Array of cumulative returns.
    """
    # Initialize cumulative returns with 1.0 (100% starting value)
    cum_returns = np.ones_like(returns, dtype=float)

    # Compute cumulative product
    for i in range(1, len(returns)):
        cum_returns[i] = cum_returns[i-1] * (1 + returns[i])

    return cum_returns

def calculate_value_at_risk(returns, confidence=0.95):
    """
    Calculate Value at Risk (VaR) for a series of daily returns.

    Parameters:
    returns (np.ndarray): Array of daily returns.
    confidence (float): Confidence level for VaR calculation.

    Returns:
        float: Value at Risk as a percentage loss.
    """
    # Sort the returns
    sorted_returns = np.sort(returns)

    # Calculate the index corresponding to the confidence level
    var_index = int((1 - confidence) * len(sorted_returns))

    # Return the VaR value (as a negative percentage)
    return -sorted_returns[var_index] * 100

def main():
    """
    Main function to run simulations and print results.
    """
    # Parameters for simulation
    mean_return = 0.05
    std_dev_return = 0.2
    n_simulations = 1000

    # Simulate returns
    daily_returns = simulate_returns(mean=mean_return, std_dev=std_dev_return, n_simulations=n_simulations)

    # Calculate cumulative returns
    cum_returns = calculate_cumulative_returns(daily_returns)

    # Calculate Value at Risk (VaR)
    var_95 = calculate_value_at_risk(daily_returns, confidence=0.95)

    # Print results
    print(f"Mean Daily Return: {mean_return:.2%}")
    print(f"Standard Deviation of Returns: {std_dev_return:.2%}")
    print(f"Value at Risk (95% Confidence): {-var_95:.2f}%")
    print(f"Maximum Cumulative Loss in Simulation: {(1 - cum_returns.min()) * 100:.2f}%")

if __name__ == "__main__":
    main()


import numpy as np

from typing import Tuple

def menger_sponge(order: int = 3, sigma: float = 0.1) -> np.ndarray:
    """
    Generate Menger sponge point cloud at given order with Gaussian noise.
    Args:
        order (int): Iteration depth (3–5).
        sigma (float): Noise scale for coordinates.
    Returns:
        np.ndarray: (N, 3) array of (x,y,z) points.
    """
    # Initialize with a base cube
    if order == 1:
        points = np.array([[-1, -1, -1], [-1, -1, 1], 
                           [-1, 1, -1], [-1, 1, 1],
                           [1, -1, -1], [1, -1, 1],
                           [1, 1, -1], [1, 1, 1]])
    else:
        # Recursive generation for higher orders
        prev_points = menger_sponge(order-1, sigma)
        # Placeholder: Simulate recursive subdivision (actual implementation required)
        points = np.random.rand(500, 3) * 2 - 1  # Dummy output; replace with actual recursive logic
    
    # Add Gaussian noise to coordinates
    if sigma > 0:
        points += np.random.normal(scale=sigma, size=points.shape)
    return points


import numpy as np

from typing import Tuple, List

def generate_menger_sponge(order: int, noise_scale: float = 0.1) -> np.ndarray:
    """
    Generate Menger sponge point cloud at given order with Gaussian noise.
    Returns (x,y,z) coordinates as a numpy array.
    """
    # Placeholder: Implement recursive subtraction for Menger sponge
    # Use np.random.normal(0, noise_scale) to perturb points
    return np.zeros((0, 3))  # Temporary placeholder

def save_sponge(order: int, noise_scales: List[float], out_dir: str = "data/sponge"):
    """Save point clouds for orders 3–5 with specified noise scales."""
    os.makedirs(out_dir, exist_ok=True)
    for sigma in noise_scales:
        points = generate_menger_sponge(order, sigma)
        np.save(f"{out_dir}/sponge_{order}_σ{sigma}.npy", points)

if __name__ == "__main__":
    import os
    save_sponge(3, [0.1, 0.2])
    save_sponge(4, [0.1, 0.2])
    save_sponge(5, [0.1, 0.2])


import numpy as np

from typing import Tuple

def gen_menger_sponge(order: int, noise_scale: float = 0.1) -> np.ndarray:
    """
    Generate point cloud of Menger sponge at specified order with Gaussian noise.
    Returns (x,y,z) coordinates.
    """
    # Placeholder: Implement recursive subtraction logic for Menger sponge
    # Use numpy to add Gaussian noise to coordinates
    raise NotImplementedError("Replace with actual implementation")


import numpy as np

from typing import List, Tuple