"""Boundary registration shim for the EE spec-ledger adapter."""
import lawvm.estonia.acquisition.rt_defaults  # noqa: F401
from lawvm.estonia.spec_ledger_adapter import EE_LEDGER_ADAPTER
from lawvm.spec_ledger import register_ledger_adapter

register_ledger_adapter(EE_LEDGER_ADAPTER)
