import random
import math

def generate_random_numbers(count=10):
    """Generate a list of random numbers between 1 and 100."""
    return [random.randint(1, 100) for _ in range(count)]

def calculate_average(numbers):
    """Calculate the average of a list of numbers."""
    if not numbers:
        return 0
    return sum(numbers) / len(numbers)

def calculate_variance(numbers, avg):
    """Calculate the variance of a list of numbers given their average."""
    squared_diffs = [(x - avg) ** 2 for x in numbers]
    return sum(squared_diffs) / len(numbers)

def main():
    # Generate random numbers
    random_numbers = generate_random_numbers(5)
    print("Generated random numbers:", random_numbers)

    # Calculate average and variance
    avg = calculate_average(random_numbers)
    variance = calculate_variance(random_numbers, avg)

    # Print results
    print(f"Average: {avg:.2f}")
    print(f"Variance: {variance:.2f}")

if __name__ == "__main__":
    main()


import numpy as np

def project_to_unit_circle(points):
    """Project 3D points onto the unit circle (2D) by normalizing their coordinates."""
    # Normalize each point to lie on the unit circle in 3D, then project onto the xy-plane
    normalized_points = points / np.linalg.norm(points, axis=1, keepdims=True)
    return normalized_points[:, :2]  # Return only x and y coordinates

from astra_tools.geometry import generate_random_numbers, calculate_average, calculate_variance