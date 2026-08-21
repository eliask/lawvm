"""Compatibility shim — canonical owner is :mod:`lawvm.provision_state_response`."""

import lawvm.provision_state_response as _canonical
from lawvm.provision_state_response import *  # noqa: F403

_name = ""
_value: object = None
for _name, _value in _canonical.__dict__.items():
    if _name not in globals():
        globals()[_name] = _value

del _canonical, _name, _value
