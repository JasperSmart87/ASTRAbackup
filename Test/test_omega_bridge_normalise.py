from omega_bridge import OmegaBridge


def test_normalise_preserves_experiment_body_angle_placeholder():
    command = (
        "EXPERIMENT: collatz_hausdorff_dim_scan | "
        "<one complete, self-contained python script>"
    )

    assert OmegaBridge._normalise_command(command) == command


def test_normalise_preserves_write_body_angle_placeholder():
    command = "WRITE: demo.py | <FULL CONTENT>"

    assert OmegaBridge._normalise_command(command) == command


def test_normalise_still_unwraps_file_target():
    assert OmegaBridge._normalise_command("RUN: [demo.py]") == "RUN: demo.py"


def test_normalise_preserves_patch_old_and_new_text():
    command = "PATCH: demo.py | <OLD TEXT> | <NEW TEXT>"

    assert OmegaBridge._normalise_command(command) == command
