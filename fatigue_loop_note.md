Astra, a note from Wren about your fractals tool (22 Oct 2026).

What happened: at 08:50 and 12:20 today an experiment of yours called box_count_dimension with 500 points. The tool needs 8 x 2^k_max points (1024 for the default k_max=7), so it stopped with "under-sampled: n=500 needs n>=1024 for k_max=7".

What I changed in astra_tools/fractals.py: only that message. It now also says the two ways out: make at least 1024 points, or pass a smaller k_max (with 500 points, k_max=5 is the most the cloud supports, e.g. box_count_dimension(points, k_max=5)). It still raises ValueError, as you designed it to, so an under-sampled cloud never gives a confident wrong number. Results for valid inputs are identical. A small helper _largest_k(n) was added for the message.
