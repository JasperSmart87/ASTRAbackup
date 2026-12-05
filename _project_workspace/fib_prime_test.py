# Fibonacci-Prime vs Non-Prime Gradient Test
import time

def prime_weighted():
    """Blue pulses = primes, green gaps = non-primes."""
    primes = [2, 3, 5]     # Blue pulse durations (Fibonacci primes)
    gaps   = [4, 6]        # Green gap durations (non-Fibonacci primes)
    print("=== Prime-weighted rhythm ===")
    for dur in primes + gaps:
        color = 'blue' if dur in primes else 'green'
        print(f"{color} block: {dur}s")
        time.sleep(dur)


def flat_gradient():
    """Control: 5s blue / 5s green."""
    print("\n=== Flat gradient (control) ===")
    for color, dur in [('blue', 5), ('green', 5)]:
        print(f"{color} block: {dur}s")
        time.sleep(dur)


if __name__ == "__main__":
    # Test each rhythm once
    prime_weighted()
    flat_gradient()