"""Pytest loads this before test modules. Isolation runs before imports of command_model."""

from __future__ import annotations

from astra_recovery.switches import install_test_isolation

install_test_isolation()
