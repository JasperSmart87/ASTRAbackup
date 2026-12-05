"""Device pick for the Vulkan llama-server (Wren, 30 Nov 2026)."""
import model_server as ms

LISTING = """
Available devices:
  Vulkan0: AMD Radeon(TM) Graphics (48808 MiB, 46368 MiB free)
  Vulkan1: AMD Radeon AI PRO R9700 (32624 MiB, 31707 MiB free)
"""

CUDA_LISTING = """
Available devices:
  CUDA0: NVIDIA GeForce RTX 4090 (24564 MiB, 24000 MiB free)
"""


def test_parse_two_vulkan_devices():
    devs = ms._parse_list_devices(LISTING)
    assert [d["id"] for d in devs] == ["Vulkan0", "Vulkan1"]
    assert devs[0]["mib"] == 48808
    assert devs[1]["mib"] == 32624
    assert devs[1]["name"] == "AMD Radeon AI PRO R9700"


def test_auto_picks_r9700_not_igpu_despite_higher_advertised_vram():
    assert ms.pick_vulkan_device(LISTING) == "Vulkan1"


def test_single_vulkan_device():
    text = "Available devices:\n  Vulkan0: AMD Radeon AI PRO R9700 (32624 MiB, 31707 MiB free)\n"
    assert ms.pick_vulkan_device(text) == "Vulkan0"


def test_only_igpu_falls_back_to_it():
    text = "Available devices:\n  Vulkan0: AMD Radeon(TM) Graphics (48808 MiB, 46368 MiB free)\n"
    assert ms.pick_vulkan_device(text) == "Vulkan0"


def test_no_devices_returns_none():
    assert ms.pick_vulkan_device("Available devices:\n") is None
    assert ms.pick_vulkan_device(CUDA_LISTING) is None


def test_flags_only_when_vulkan(monkeypatch):
    monkeypatch.setattr(ms, "_is_vulkan_build", lambda: False)
    assert ms.vulkan_device_flags(mmproj_offload=True) == []
    monkeypatch.setattr(ms, "_is_vulkan_build", lambda: True)
    monkeypatch.setattr(ms, "resolve_llama_device", lambda: "Vulkan1")
    assert ms.vulkan_device_flags(mmproj_offload=True) == [
        "--device", "Vulkan1", "--mmproj-device", "Vulkan1",
    ]
    assert ms.vulkan_device_flags(mmproj_offload=False) == ["--device", "Vulkan1"]
    monkeypatch.setattr(ms, "resolve_llama_device", lambda: None)
    assert ms.vulkan_device_flags(mmproj_offload=True) == []


def test_env_override(monkeypatch):
    monkeypatch.setattr(ms, "_is_vulkan_build", lambda: True)
    monkeypatch.setenv("ASTRA_LLAMA_DEVICE", "Vulkan0")
    assert ms.resolve_llama_device() == "Vulkan0"
    monkeypatch.setenv("ASTRA_LLAMA_DEVICE", "none")
    assert ms.resolve_llama_device() is None
    monkeypatch.setenv("ASTRA_LLAMA_DEVICE", "auto")
    monkeypatch.setattr(ms, "_list_devices_text", lambda: LISTING)
    assert ms.resolve_llama_device() == "Vulkan1"
    monkeypatch.delenv("ASTRA_LLAMA_DEVICE", raising=False)
    assert ms.resolve_llama_device() == "Vulkan1"
